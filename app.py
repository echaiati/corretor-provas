"""
Corretor de provas objetivas - Licença de Uso

Copyright (c) 2026 Euber Chaia Cotta e Silva.

Este software pode ser utilizado, copiado, estudado, modificado, adaptado e distribuído 
livremente, para fins pessoais, acadêmicos, institucionais ou comerciais, desde que seja 
mantida a referência ao autor original: Euber Chaia Cotta e Silva.

É permitida a criação de versões derivadas, melhorias, customizações e integrações a 
partir deste código, desde que os créditos originais sejam preservados em local visível 
na documentação, no código-fonte ou no repositório do projeto.

Este software é fornecido “no estado em que se encontra”, sem garantias de qualquer 
natureza, expressas ou implícitas. O autor original não se responsabiliza por eventuais 
danos, perdas, falhas, inconsistências, uso inadequado ou resultados decorrentes da 
utilização, modificação ou distribuição deste software.

Ao utilizar, modificar ou distribuir este código, o usuário declara estar ciente e de 
acordo com os termos desta licença.
"""
 
from __future__ import annotations

import csv
import io
import math
import re
import textwrap
import unicodedata
import zipfile
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import cv2
import fitz  # PyMuPDF
import numpy as np
import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

try:
    import pytesseract
except Exception:
    pytesseract = None

LETTERS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


@dataclass
class GridConfig:
    x_pct: float = 5.5
    y_pct: float = 30.0
    w_pct: float = 89.5
    h_pct: float = 28.5
    questions: int = 10
    options: int = 5
    mark_threshold: float = 0.14
    dominance_ratio: float = 1.25
    inner_radius_ratio: float = 0.23
    align_to_model: bool = True


@dataclass
class NameConfig:
    auto_from_marker: bool = True
    search_x_pct: float = 8.0
    search_y_pct: float = 18.0
    search_w_pct: float = 70.0
    search_h_pct: float = 16.0
    height_above_ratio: float = 3.2
    gap_above_px: int = 6
    psm: int = 7
    lang: str = "por"


@dataclass
class PageImage:
    source_name: str
    page_label: str
    image: np.ndarray


@dataclass
class RosterEntry:
    nome: str
    matricula: str = ""
    email: str = ""


@dataclass
class MarkerDetection:
    tl: Tuple[int, int, int, int]
    tr: Tuple[int, int, int, int]
    bl: Tuple[int, int, int, int]
    br: Tuple[int, int, int, int]
    binary: np.ndarray


@dataclass
class NameMarkerDetection:
    box: Tuple[int, int, int, int]
    ocr_rect: Tuple[int, int, int, int]
    binary: np.ndarray


# -----------------------------
# Normalização / roster
# -----------------------------

def normalize_text(value: str) -> str:
    value = str(value or "").strip()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^A-Za-z0-9@._ -]+", " ", value.upper())
    value = re.sub(r"\s+", " ", value).strip()
    return value


def normalize_name(value: str) -> str:
    text = normalize_text(value)
    text = re.sub(r"[^A-Z ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def similarity(a: str, b: str) -> float:
    a_norm = normalize_name(a)
    b_norm = normalize_name(b)
    if not a_norm or not b_norm:
        return 0.0
    if a_norm == b_norm:
        return 1.0
    seq = SequenceMatcher(None, a_norm, b_norm).ratio()
    ta = set(a_norm.split())
    tb = set(b_norm.split())
    overlap = len(ta & tb) / max(1, len(ta | tb))
    return (0.7 * seq) + (0.3 * overlap)


def pick_column(columns: Sequence[str], aliases: Sequence[str]) -> Optional[str]:
    normalized = {normalize_text(col): col for col in columns}
    alias_keys = [normalize_text(alias) for alias in aliases]
    for key in alias_keys:
        if key in normalized:
            return normalized[key]
    for norm_col, original in normalized.items():
        for key in alias_keys:
            if key and (key in norm_col or norm_col in key):
                return original
    return None


def decode_text_with_fallbacks(data: bytes) -> str:
    encodings = ["utf-8-sig", "utf-8", "cp1252", "latin1"]
    last_error: Optional[Exception] = None
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except Exception as exc:
            last_error = exc
    raise ValueError("Não foi possível decodificar o CSV. Salve a planilha como CSV UTF-8 ou XLSX e tente novamente.") from last_error


def detect_delimiter(text: str) -> str:
    sample_lines = [ln for ln in text.splitlines()[:10] if ln.strip()]
    candidates = [';', ',', '\t']
    scored = []
    for delim in candidates:
        counts = [ln.count(delim) for ln in sample_lines]
        scored.append((sum(counts), delim))
    scored.sort(reverse=True)
    return scored[0][1] if scored and scored[0][0] > 0 else ';'


def read_csv_with_fallbacks(data: bytes) -> pd.DataFrame:
    text = decode_text_with_fallbacks(data)
    delimiter = detect_delimiter(text)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    rows = [[str(cell).strip() for cell in row] for row in rows]
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError("O CSV enviado está vazio.")

    header_aliases = {
        'nome': ['nome', 'aluno', 'nome do aluno', 'discente', 'estudante', 'name'],
        'matricula': ['matricula', 'matrícula', 'registro', 'ra', 'codigo', 'código', 'id'],
        'email': ['email', 'e-mail', 'mail', 'email institucional'],
    }
    header_row_idx = 0
    best_score = -1
    for i, row in enumerate(rows[:20]):
        norms = [normalize_text(cell) for cell in row if str(cell).strip()]
        score = 0
        for norm in norms:
            for aliases in header_aliases.values():
                for alias in aliases:
                    key = normalize_text(alias)
                    if key and (norm == key or key in norm or norm in key):
                        score += 1
                        break
        if score > best_score:
            best_score = score
            header_row_idx = i
    header = rows[header_row_idx]
    data_rows = rows[header_row_idx + 1:]
    width = max(len(header), max((len(r) for r in data_rows), default=0))
    header = header + [''] * (width - len(header))
    data_rows = [r + [''] * (width - len(r)) for r in data_rows]
    columns = []
    seen = {}
    for idx, col in enumerate(header):
        base = str(col).strip() or f'coluna_{idx+1}'
        n = seen.get(base, 0)
        seen[base] = n + 1
        columns.append(base if n == 0 else f'{base}_{n+1}')
    df = pd.DataFrame(data_rows, columns=columns, dtype=str)
    df = df.replace({None: '', 'nan': '', 'NaN': ''}).fillna('')
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [str(c).strip() for c in df.columns if str(c).strip()]]
    # remove linhas totalmente vazias
    if not df.empty:
        mask = df.apply(lambda row: any(str(v).strip() for v in row), axis=1)
        df = df.loc[mask].reset_index(drop=True)
    return df


def parse_roster_file(uploaded_file) -> List[RosterEntry]:
    name = uploaded_file.name.lower()
    data = uploaded_file.getvalue()
    if name.endswith(".csv"):
        df = read_csv_with_fallbacks(data)
    elif name.endswith(".xlsx"):
        df = pd.read_excel(io.BytesIO(data), dtype=str)
    else:
        raise ValueError("A lista da turma deve estar em CSV ou XLSX.")

    df.columns = [str(c).strip() for c in df.columns]
    nome_col = pick_column(df.columns, ["nome", "aluno", "nome do aluno", "discente", "estudante", "name"])
    matricula_col = pick_column(df.columns, ["matricula", "matrícula", "registro", "ra", "codigo", "código", "id"])
    email_col = pick_column(df.columns, ["email", "e-mail", "mail"])

    if nome_col is None:
        raise ValueError("Não encontrei a coluna de nome. Esta versão aceita cabeçalhos como Nome, Aluno, Nome do Aluno e também CSV com uma primeira linha de título antes do cabeçalho.")

    entries: List[RosterEntry] = []
    for _, row in df.iterrows():
        nome = str(row.get(nome_col, "") or "").strip()
        matricula = str(row.get(matricula_col, "") or "").strip() if matricula_col else ""
        email = str(row.get(email_col, "") or "").strip() if email_col else ""
        if not nome or nome.lower() == "nan":
            continue
        entries.append(RosterEntry(nome=nome, matricula=matricula, email=email))
    if not entries:
        raise ValueError("A lista enviada não possui alunos válidos.")
    return entries


# -----------------------------
# Arquivos / imagens
# -----------------------------

def pdf_page_to_rgb(page: fitz.Page, zoom: float = 2.5) -> np.ndarray:
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        img = cv2.cvtColor(img, cv2.COLOR_RGBA2RGB)
    return img


def uploaded_file_to_pages(uploaded_file) -> List[PageImage]:
    name = uploaded_file.name
    lower_name = name.lower()
    data = uploaded_file.getvalue()

    if lower_name.endswith(".pdf"):
        doc = fitz.open(stream=data, filetype="pdf")
        pages: List[PageImage] = []
        for i, page in enumerate(doc, start=1):
            pages.append(PageImage(source_name=name, page_label=f"p{i:03d}", image=pdf_page_to_rgb(page)))
        return pages

    pil_img = Image.open(io.BytesIO(data)).convert("RGB")
    return [PageImage(source_name=name, page_label="p001", image=np.array(pil_img))]


# -----------------------------
# Utilitários geométricos
# -----------------------------

def pct_rect(image: np.ndarray, x_pct: float, y_pct: float, w_pct: float, h_pct: float) -> Tuple[int, int, int, int]:
    h, w = image.shape[:2]
    x = max(0, int(w * x_pct / 100.0))
    y = max(0, int(h * y_pct / 100.0))
    ww = max(1, int(w * w_pct / 100.0))
    hh = max(1, int(h * h_pct / 100.0))
    x2 = min(w, x + ww)
    y2 = min(h, y + hh)
    return x, y, x2 - x, y2 - y


def crop_rect(image: np.ndarray, rect: Tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = rect
    return image[y:y + h, x:x + w]


def rect_center(box: Tuple[int, int, int, int]) -> Tuple[float, float]:
    x, y, w, h = box
    return x + w / 2.0, y + h / 2.0


def draw_rect(draw: ImageDraw.ImageDraw, rect: Tuple[int, int, int, int], color: Tuple[int, int, int], label: str = ""):
    x, y, w, h = rect
    draw.rectangle((x, y, x + w, y + h), outline=color, width=4)
    if label:
        draw.text((x + 4, max(0, y - 18)), label, fill=color)


# -----------------------------
# Grade do gabarito
# -----------------------------

def threshold_dark_regions(crop: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, th = cv2.threshold(blur, 90, 255, cv2.THRESH_BINARY_INV)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=2)
    return th


def order_points(pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype=np.float32)
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1).reshape(-1)
    tl = pts[np.argmin(s)]
    br = pts[np.argmax(s)]
    tr = pts[np.argmin(diff)]
    bl = pts[np.argmax(diff)]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def detect_grid_markers(image: np.ndarray, cfg: GridConfig) -> MarkerDetection:
    rect = pct_rect(image, cfg.x_pct, cfg.y_pct, cfg.w_pct, cfg.h_pct)
    crop = crop_rect(image, rect)
    binary = threshold_dark_regions(crop)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise ValueError("Não encontrei a grade do gabarito na área informada.")

    ch, cw = crop.shape[:2]
    best = None
    best_score = -1.0
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 0.18 * (cw * ch):
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) >= 4:
            box_pts = approx.reshape(-1, 2).astype(np.float32)
            rect_pts = cv2.boxPoints(cv2.minAreaRect(box_pts))
        else:
            rect_pts = cv2.boxPoints(cv2.minAreaRect(cnt))
        rect_pts = order_points(rect_pts)
        width_a = np.linalg.norm(rect_pts[1] - rect_pts[0])
        width_b = np.linalg.norm(rect_pts[2] - rect_pts[3])
        height_a = np.linalg.norm(rect_pts[3] - rect_pts[0])
        height_b = np.linalg.norm(rect_pts[2] - rect_pts[1])
        width = max(width_a, width_b)
        height = max(height_a, height_b)
        aspect = width / max(height, 1.0)
        if aspect < 2.1 or aspect > 3.6:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        score = area / (cw * ch) - abs(aspect - 2.7) * 0.05 - abs((x + w / 2) - cw / 2) / cw * 0.1
        if score > best_score:
            best = rect_pts
            best_score = score

    if best is None:
        raise ValueError("Não foi possível localizar o retângulo principal da grade do gabarito.")

    def point_box(pt):
        x, y = int(pt[0]), int(pt[1])
        return (x - 3, y - 3, 6, 6)

    tl, tr, br, bl = best
    return MarkerDetection(tl=point_box(tl), tr=point_box(tr), bl=point_box(bl), br=point_box(br), binary=binary)


def warp_grid(image: np.ndarray, cfg: GridConfig) -> Tuple[np.ndarray, MarkerDetection, Tuple[int, int, int, int]]:
    rect = pct_rect(image, cfg.x_pct, cfg.y_pct, cfg.w_pct, cfg.h_pct)
    crop = crop_rect(image, rect)
    det = detect_grid_markers(image, cfg)
    tl = np.array([det.tl[0] + 3, det.tl[1] + 3], dtype=np.float32)
    tr = np.array([det.tr[0] + 3, det.tr[1] + 3], dtype=np.float32)
    br = np.array([det.br[0] + 3, det.br[1] + 3], dtype=np.float32)
    bl = np.array([det.bl[0] + 3, det.bl[1] + 3], dtype=np.float32)

    src = np.float32([tl, tr, br, bl])
    width_a = np.linalg.norm(br - bl)
    width_b = np.linalg.norm(tr - tl)
    height_a = np.linalg.norm(tr - br)
    height_b = np.linalg.norm(tl - bl)
    out_w = max(900, int(round(max(width_a, width_b))))
    out_h = max(400, int(round(max(height_a, height_b))))
    dst = np.float32([[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]])
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(crop, M, (out_w, out_h))
    return warped, det, rect


def align_image_to_model(image: np.ndarray, model_image: np.ndarray) -> np.ndarray:
    gray_a = cv2.cvtColor(model_image, cv2.COLOR_RGB2GRAY)
    gray_b = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    orb = cv2.ORB_create(2500)
    kpa, desa = orb.detectAndCompute(gray_a, None)
    kpb, desb = orb.detectAndCompute(gray_b, None)
    if desa is None or desb is None or len(kpa) < 8 or len(kpb) < 8:
        return image
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    matches = matcher.match(desb, desa)
    if len(matches) < 12:
        return image
    matches = sorted(matches, key=lambda m: m.distance)[:250]
    src_pts = np.float32([kpb[m.queryIdx].pt for m in matches]).reshape(-1, 1, 2)
    dst_pts = np.float32([kpa[m.trainIdx].pt for m in matches]).reshape(-1, 1, 2)
    H, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, 5.0)
    if H is None:
        return image
    h, w = model_image.shape[:2]
    aligned = cv2.warpPerspective(image, H, (w, h), borderMode=cv2.BORDER_REPLICATE)
    return aligned


def binarize_warped_grid(warped: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(warped, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    th = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 41, 12)
    th = cv2.morphologyEx(th, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=1)
    return th


def cell_rect(col: int, row: int, total_cols: int, total_rows: int, width: int, height: int) -> Tuple[int, int, int, int]:
    x1 = int(round(col * width / total_cols))
    x2 = int(round((col + 1) * width / total_cols))
    y1 = int(round(row * height / total_rows))
    y2 = int(round((row + 1) * height / total_rows))
    return x1, y1, x2 - x1, y2 - y1


def detect_answers_from_warped(warped: np.ndarray, cfg: GridConfig) -> Tuple[List[str], np.ndarray, List[List[float]]]:
    binary = binarize_warped_grid(warped)
    h, w = binary.shape[:2]
    total_cols = cfg.questions + 2
    total_rows = cfg.options + 2
    answers: List[str] = []
    intensities: List[List[float]] = []

    for q in range(cfg.questions):
        row_vals: List[float] = []
        col_idx = q + 1
        for opt in range(cfg.options):
            row_idx = opt + 1
            x, y, cw, ch = cell_rect(col_idx, row_idx, total_cols, total_rows, w, h)
            cx = x + cw / 2.0
            cy = y + ch / 2.0
            radius = max(4, int(min(cw, ch) * cfg.inner_radius_ratio))
            yy, xx = np.ogrid[:h, :w]
            mask = (xx - cx)  2 + (yy - cy)  2 <= radius  2
            cell_vals = binary[mask]
            fill_ratio = float(np.count_nonzero(cell_vals)) / max(1, cell_vals.size)
            row_vals.append(fill_ratio)
        intensities.append(row_vals)
        top_idx = int(np.argmax(row_vals))
        top_val = row_vals[top_idx]
        sorted_vals = sorted(row_vals, reverse=True)
        second_val = sorted_vals[1] if len(sorted_vals) > 1 else 0.0
        if top_val < cfg.mark_threshold:
            answers.append("-")
        elif second_val > 0 and (top_val / max(second_val, 1e-9)) < cfg.dominance_ratio:
            answers.append("*")
        else:
            answers.append(LETTERS[top_idx])
    return answers, binary, intensities


def detect_answers(image: np.ndarray, cfg: GridConfig, model_image: Optional[np.ndarray] = None) -> Tuple[List[str], np.ndarray, List[List[float]], np.ndarray, MarkerDetection, Tuple[int, int, int, int]]:
    work = image
    if cfg.align_to_model and model_image is not None:
        work = align_image_to_model(image, model_image)
    warped, det, rect = warp_grid(work, cfg)
    answers, binary, intensities = detect_answers_from_warped(warped, cfg)
    return answers, binary, intensities, warped, det, rect


# -----------------------------
# Nome manuscrito por marcador
# -----------------------------

def detect_name_marker(image: np.ndarray, cfg: NameConfig) -> NameMarkerDetection:
    rect = pct_rect(image, cfg.search_x_pct, cfg.search_y_pct, cfg.search_w_pct, cfg.search_h_pct)
    crop = crop_rect(image, rect)
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, th = cv2.threshold(blur, 110, 255, cv2.THRESH_BINARY_INV)
    # linha horizontal grossa
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (31, 3))
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, kernel, iterations=2)
    th = cv2.morphologyEx(th, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=1)

    contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates: List[Tuple[float, Tuple[int, int, int, int]]] = []
    h, w = crop.shape[:2]
    for cnt in contours:
        x, y, ww, hh = cv2.boundingRect(cnt)
        area = ww * hh
        if ww < 0.25 * w or hh < 6 or hh > 50:
            continue
        fill = cv2.contourArea(cnt) / max(1, area)
        if fill < 0.55:
            continue
        # favorece linha longa, baixa e central
        score = (ww / max(1, hh)) + (ww / w) * 10.0 - abs((x + ww / 2) - (w / 2)) / w
        candidates.append((score, (x, y, ww, hh)))
    if not candidates:
        raise ValueError("Não encontrei a barra preta de referência do nome.")
    candidates.sort(key=lambda t: t[0], reverse=True)
    x, y, ww, hh = candidates[0][1]
    abs_box = (rect[0] + x, rect[1] + y, ww, hh)
    ocr_h = max(20, int(hh * cfg.height_above_ratio))
    ocr_rect = (
        abs_box[0],
        max(0, abs_box[1] - cfg.gap_above_px - ocr_h),
        abs_box[2],
        ocr_h,
    )
    return NameMarkerDetection(box=abs_box, ocr_rect=ocr_rect, binary=th)


def preprocess_name_variants(crop: np.ndarray) -> List[np.ndarray]:
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    gray = cv2.fastNlMeansDenoising(gray, None, 10, 7, 21)
    gray = cv2.resize(gray, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
    otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    adaptive = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11)
    adaptive_inv = cv2.bitwise_not(cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 11))
    return [gray, otsu, adaptive, adaptive_inv]


def sanitize_ocr_text(text: str) -> str:
    text = text.replace("\n", " ").replace("\x0c", " ")
    text = normalize_name(text)
    text = re.sub(r"\b[A-Z]\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def best_ocr_candidate(candidates: Sequence[str], roster: Sequence[RosterEntry]) -> str:
    cleaned = [sanitize_ocr_text(c) for c in candidates if sanitize_ocr_text(c)]
    if not cleaned:
        return ""
    if not roster:
        cleaned.sort(key=len, reverse=True)
        return cleaned[0]
    best_text = ""
    best_score = -1.0
    for text in cleaned:
        score = max((similarity(text, r.nome) for r in roster), default=0.0)
        if score > best_score or (abs(score - best_score) < 1e-9 and len(text) > len(best_text)):
            best_text = text
            best_score = score
    return best_text


def ocr_available() -> bool:
    if pytesseract is None:
        return False
    try:
        _ = pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def extract_name_with_ocr(image: np.ndarray, cfg: NameConfig, roster: Sequence[RosterEntry]) -> Tuple[str, np.ndarray, Optional[NameMarkerDetection], List[str]]:
    if not ocr_available():
        raise RuntimeError("O tesseract não está instalado ou não está no seu PATH. Consulte o arquivo README para mais informações.")
    det = detect_name_marker(image, cfg)
    crop = crop_rect(image, det.ocr_rect)
    variants = preprocess_name_variants(crop)
    config = f"--oem 3 --psm {cfg.psm}"
    raw_candidates: List[str] = []
    for variant in variants:
        try:
            text = pytesseract.image_to_string(variant, lang=cfg.lang, config=config)
        except Exception:
            text = ""
        if text:
            raw_candidates.append(text)
    chosen = best_ocr_candidate(raw_candidates, roster)
    cleaned = [sanitize_ocr_text(t) for t in raw_candidates if sanitize_ocr_text(t)]
    preview = variants[1] if len(variants) > 1 else variants[0]
    return chosen, preview, det, cleaned


# -----------------------------
# Correção / matching
# -----------------------------

def normalize_answer_key(raw: str, questions: int, options: int) -> List[str]:
    allowed = LETTERS[:options]
    cleaned = re.findall(r"[A-Za-z]", raw.upper())
    result = [c for c in cleaned if c in allowed]
    if len(result) != questions:
        raise ValueError(f"O gabarito precisa ter exatamente {questions} respostas válidas entre {', '.join(allowed)}.")
    return result


def compare_answers(student: Sequence[str], answer_key: Sequence[str]) -> Tuple[int, List[str]]:
    details = []
    correct = 0
    for s, g in zip(student, answer_key):
        if s == g:
            correct += 1
            details.append("C")
        elif s == "-":
            details.append("Branco")
        elif s == "*":
            details.append("Amb.")
        else:
            details.append("E")
    return correct, details


def is_blank_sheet(student: Sequence[str]) -> bool:
    return bool(student) and all(str(s).strip() == "-" for s in student)


def match_roster(ocr_name: str, source_name: str, roster: Sequence[RosterEntry]) -> Tuple[str, str, str, float, str]:
    base = re.sub(r"\.[^.]+$", "", source_name).strip()
    raw_label = ocr_name.strip() or base
    if not roster:
        return raw_label, raw_label, "", 0.0, "Sem lista"

    search_blob = f"{source_name} {ocr_name}"
    digits = re.findall(r"\d{6,}", search_blob)
    if digits:
        for entry in roster:
            if entry.matricula and entry.matricula in digits:
                return raw_label, entry.nome, entry.matricula, 1.0, "Matrícula"

    best = None
    best_score = -1.0
    for entry in roster:
        score_name = similarity(ocr_name, entry.nome) if ocr_name else 0.0
        score_file = similarity(base, entry.nome) if base else 0.0
        score_email = 0.0
        if entry.email and entry.email.lower() in search_blob.lower():
            score_email = 1.0
        score = max(score_name, score_file, score_email)
        if score > best_score:
            best_score = score
            best = entry

    if best is None or best_score < 0.60:
        return raw_label, raw_label, "", best_score if best_score >= 0 else 0.0, "Sem correspondência"
    if best_score >= 0.94:
        strat = "OCR muito provável"
    elif best_score >= 0.82:
        strat = "OCR provável"
    else:
        strat = "Revisar"
    return raw_label, best.nome, best.matricula, best_score, strat


# -----------------------------
# Relatórios
# -----------------------------

def dataframe_to_xlsx_bytes(df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Resultados")
    output.seek(0)
    return output.read()


def fit_text(c: canvas.Canvas, text: str, x: float, y: float, max_width: float, font_name: str = "Helvetica", max_size: int = 10, min_size: int = 6):
    for size in range(max_size, min_size - 1, -1):
        if stringWidth(text, font_name, size) <= max_width:
            c.setFont(font_name, size)
            c.drawString(x, y, text)
            return
    c.setFont(font_name, min_size)
    shortened = textwrap.shorten(text, width=max(10, int(max_width / 3.2)), placeholder="...")
    c.drawString(x, y, shortened)


def generate_roster_reference_pdf(roster: Sequence[RosterEntry]) -> bytes:
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    def header(page_num: int):
        c.setFont("Helvetica-Bold", 14)
        c.drawString(2 * cm, height - 2 * cm, "Espelho de conferência da turma")
        c.setFont("Helvetica", 9)
        c.drawString(2 * cm, height - 2.6 * cm, f"Total de alunos: {len(roster)}")
        c.drawRightString(width - 2 * cm, height - 2.6 * cm, f"Página {page_num}")
        y = height - 3.4 * cm
        c.setFillColor(colors.lightgrey)
        c.rect(2 * cm, y, width - 4 * cm, 0.7 * cm, fill=1, stroke=0)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(2.2 * cm, y + 0.23 * cm, "MATRÍCULA")
        c.drawString(6.0 * cm, y + 0.23 * cm, "NOME")
        c.drawString(17.0 * cm, y + 0.23 * cm, "OBS.")
        return y - 0.1 * cm

    y = header(1)
    page_num = 1
    row_h = 0.7 * cm
    for entry in roster:
        if y < 2 * cm:
            c.showPage()
            page_num += 1
            y = header(page_num)
        c.setFont("Helvetica", 9)
        c.drawString(2.2 * cm, y - 0.45 * cm, entry.matricula)
        fit_text(c, entry.nome, 6.0 * cm, y - 0.45 * cm, 10.5 * cm, max_size=9)
        c.line(17.0 * cm, y - 0.55 * cm, width - 2 * cm, y - 0.55 * cm)
        c.setStrokeColor(colors.HexColor("#CCCCCC"))
        c.line(2 * cm, y - 0.65 * cm, width - 2 * cm, y - 0.65 * cm)
        c.setStrokeColor(colors.black)
        y -= row_h

    c.save()
    buffer.seek(0)
    return buffer.read()


def generate_review_report_pdf(df: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=landscape(A4))
    width, height = landscape(A4)
    margin = 1.2 * cm
    headers = ["arquivo", "pagina", "nome_bruto", "nome_oficial", "matricula", "confianca", "estrategia", "situacao", "acertos", "nota"]
    col_widths = [4.0 * cm, 1.3 * cm, 4.0 * cm, 4.8 * cm, 2.6 * cm, 1.5 * cm, 2.8 * cm, 2.3 * cm, 1.5 * cm, 1.5 * cm]
    row_h = 0.65 * cm

    def draw_header(page_num: int):
        c.setFont("Helvetica-Bold", 13)
        c.drawString(margin, height - margin, "Relatório de conferência da correção")
        c.setFont("Helvetica", 8)
        c.drawRightString(width - margin, height - margin, f"Página {page_num}")
        y = height - margin - 0.9 * cm
        c.setFillColor(colors.HexColor("#D9E2F3"))
        x = margin
        for head, cw in zip(headers, col_widths):
            c.rect(x, y, cw, row_h, fill=1, stroke=1)
            c.setFillColor(colors.black)
            fit_text(c, head, x + 0.1 * cm, y + 0.18 * cm, cw - 0.2 * cm, font_name="Helvetica-Bold", max_size=8)
            c.setFillColor(colors.HexColor("#D9E2F3"))
            x += cw
        c.setFillColor(colors.black)
        return y - row_h

    page_num = 1
    y = draw_header(page_num)
    for _, row in df.iterrows():
        if y < margin + row_h:
            c.showPage()
            page_num += 1
            y = draw_header(page_num)
        values = [str(row.get(h, "")) for h in headers]
        x = margin
        for value, cw in zip(values, col_widths):
            c.rect(x, y, cw, row_h, fill=0, stroke=1)
            fit_text(c, value, x + 0.1 * cm, y + 0.18 * cm, cw - 0.2 * cm, max_size=7)
            x += cw
        y -= row_h

    c.save()
    buffer.seek(0)
    return buffer.read()


# -----------------------------
# Preview / UI helpers
# -----------------------------

def draw_preview(image: np.ndarray, grid_cfg: GridConfig, name_cfg: NameConfig) -> Image.Image:
    pil = Image.fromarray(image.copy())
    draw = ImageDraw.Draw(pil)
    draw_rect(draw, pct_rect(image, grid_cfg.x_pct, grid_cfg.y_pct, grid_cfg.w_pct, grid_cfg.h_pct), (255, 0, 0), "GRADE")
    draw_rect(draw, pct_rect(image, name_cfg.search_x_pct, name_cfg.search_y_pct, name_cfg.search_w_pct, name_cfg.search_h_pct), (0, 180, 255), "BUSCA NOME")
    if name_cfg.auto_from_marker:
        try:
            det = detect_name_marker(image, name_cfg)
            draw_rect(draw, det.box, (255, 255, 0), "MARCA NOME")
            draw_rect(draw, det.ocr_rect, (0, 255, 255), "OCR NOME")
        except Exception:
            pass
    return pil


def build_result_zip(files: Sequence[Tuple[str, bytes]]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, data in files:
            zf.writestr(filename, data)
    out.seek(0)
    return out.read()


# -----------------------------
# Streamlit
# -----------------------------

def main():
    st.set_page_config(page_title="Corretor de provas", layout="wide")
    st.title("Corretor de provas objetivas")
    st.caption("Versão ajustada para PDF único em ordem alfabética da lista da turma, sem OCR do nome do aluno.")

    with st.sidebar:
        st.header("Parâmetros")
        questions = int(st.number_input("Quantidade de questões", min_value=1, max_value=100, value=10, step=1))
        options = int(st.number_input("Alternativas por questão", min_value=2, max_value=10, value=5, step=1))
        score_total = float(st.number_input("Valor total da prova", min_value=0.0, value=30.0, step=1.0, format="%.2f"))
        gabarito_raw = st.text_input("Gabarito", value="ACCDCADAA C".replace(" ", ""))

        st.checkbox("Alinhar automaticamente as folhas ao modelo", value=True, key="align_to_model")

        st.subheader("Área do gabarito na folha")
        gx = st.slider("Margem esquerda (%)", 0.0, 40.0, 5.5, 0.5)
        gy = st.slider("Margem superior (%)", 0.0, 60.0, 30.0, 0.5)
        gw = st.slider("Largura da grade (%)", 20.0, 95.0, 89.5, 0.5)
        gh = st.slider("Altura da grade (%)", 8.0, 40.0, 28.5, 0.5)
        mark_threshold = st.slider("Limiar de marcação", 0.01, 0.60, 0.14, 0.01)
        dominance_ratio = st.slider("Razão mínima entre melhor e segunda melhor", 1.00, 3.00, 1.25, 0.05)
        inner_radius = st.slider("Raio interno de leitura da bolha", 0.10, 0.40, 0.23, 0.01)

        st.subheader("Barra de referência do nome")
        auto_name = st.checkbox("Detectar automaticamente a barra preta do nome (apenas visual)", value=True)
        nx = st.slider("Busca do nome - margem esquerda (%)", 0.0, 60.0, 8.0, 0.5)
        ny = st.slider("Busca do nome - margem superior (%)", 0.0, 50.0, 18.0, 0.5)
        nw = st.slider("Busca do nome - largura (%)", 10.0, 90.0, 70.0, 0.5)
        nh = st.slider("Busca do nome - altura (%)", 4.0, 30.0, 16.0, 0.5)
        name_height_ratio = st.slider("Altura OCR acima da barra (x altura da barra)", 1.0, 8.0, 3.2, 0.1)
        name_gap = st.slider("Espaço entre barra e OCR (px)", 0, 30, 6, 1)

        grid_cfg = GridConfig(
            x_pct=gx,
            y_pct=gy,
            w_pct=gw,
            h_pct=gh,
            questions=questions,
            options=options,
            mark_threshold=mark_threshold,
            dominance_ratio=dominance_ratio,
            inner_radius_ratio=inner_radius,
            align_to_model=st.session_state.align_to_model,
        )
        name_cfg = NameConfig(
            auto_from_marker=auto_name,
            search_x_pct=nx,
            search_y_pct=ny,
            search_w_pct=nw,
            search_h_pct=nh,
            height_above_ratio=name_height_ratio,
            gap_above_px=name_gap,
            psm=7,
            lang="por",
        )

    left, right = st.columns([1, 1])

    with left:
        st.subheader("1. Modelo da prova")
        model_file = st.file_uploader(
            "Envie a primeira folha da prova modelo ou o gabarito do professor",
            type=["png", "jpg", "jpeg", "pdf"],
            key="model",
        )
        model_image = None
        if model_file is not None:
            try:
                model_pages = uploaded_file_to_pages(model_file)
                model_image = model_pages[0].image
                st.image(draw_preview(model_image, grid_cfg, name_cfg), caption="Pré-visualização do modelo", use_container_width=True)
                sample_answers, binary, intensities, warped, det, rect = detect_answers(model_image, grid_cfg, None)
                st.write("Leitura do modelo:", " ".join(sample_answers))
                try:
                    answer_key = normalize_answer_key(gabarito_raw, questions, options)
                    if sample_answers != answer_key:
                        st.warning("A leitura da prova-modelo não bate com o gabarito digitado. Ajuste a área, o limiar ou o raio interno.")
                except Exception:
                    pass
                df_int = pd.DataFrame(intensities, columns=LETTERS[:options])
                df_int.insert(0, "Questão", [f"Q{i+1}" for i in range(questions)])
                st.dataframe(df_int, use_container_width=True)
                st.image(warped, caption="Grade alinhada", use_container_width=True)
                st.image(binary, caption="Recorte binarizado da grade", use_container_width=True)
                if auto_name:
                    try:
                        ocr_name, ocr_preview, name_det, cands = extract_name_with_ocr(model_image, name_cfg, [])
                        if name_det is not None:
                            st.image(ocr_preview, caption=f"Pré-processamento do campo de nome | OCR: {ocr_name or '(vazio)'}", use_container_width=True)
                    except Exception as exc:
                        st.info("A barra do nome foi mantida apenas como referência visual do layout. Nesta versão, a associação do aluno é feita pela ordem da lista.")
            except Exception as exc:
                st.error(f"Falha ao processar o modelo: {exc}")

    with right:
        st.subheader("2. Lista da turma")
        roster_file = st.file_uploader("Envie a lista em CSV ou XLSX", type=["csv", "xlsx"], key="roster")
        roster: List[RosterEntry] = []
        if roster_file is not None:
            try:
                roster = parse_roster_file(roster_file)
                st.success(f"Lista carregada com {len(roster)} alunos.")
                df_roster = pd.DataFrame([
                    {"ordem": i + 1, "nome": e.nome, "matricula": e.matricula, "email": e.email}
                    for i, e in enumerate(roster)
                ])
                st.dataframe(df_roster, use_container_width=True)
                roster_pdf = generate_roster_reference_pdf(roster)
                st.download_button("Baixar espelho da turma (PDF)", data=roster_pdf, file_name="espelho_turma.pdf", mime="application/pdf")
            except Exception as exc:
                st.error(f"Falha ao processar a lista: {exc}")

        st.subheader("3. Gabaritos dos alunos")
        student_files = st.file_uploader(
            "Envie o PDF único com os gabaritos já em ordem alfabética, seguindo exatamente a ordem da lista.",
            type=["png", "jpg", "jpeg", "pdf"],
            accept_multiple_files=True,
            key="students",
        )

        try:
            answer_key = normalize_answer_key(gabarito_raw, questions, options)
            st.success("Gabarito válido: " + " ".join(answer_key))
        except ValueError as exc:
            answer_key = []
            st.error(str(exc))

        if student_files and answer_key:
            all_pages: List[PageImage] = []
            for file in student_files:
                all_pages.extend(uploaded_file_to_pages(file))
            st.info(f"Total de folhas identificadas para correção: {len(all_pages)}")
            if roster:
                if len(all_pages) != len(roster):
                    st.warning(
                        f"Atenção: foram identificadas {len(all_pages)} folhas e a lista possui {len(roster)} alunos. "
                        "A associação será feita estritamente pela ordem da lista."
                    )
                else:
                    st.success("Quantidade de folhas confere com a quantidade de alunos da lista.")
            else:
                st.warning("Nenhuma lista da turma foi enviada. O sistema corrigirá as páginas, mas não conseguirá associá-las aos alunos.")

            results = []
            details = []
            points_per_question = score_total / max(1, questions)
            progress = st.progress(0)

            for idx, page in enumerate(all_pages, start=1):
                try:
                    detected, _, intensities, warped, marker_det, _ = detect_answers(page.image, grid_cfg, model_image)
                    correct, per_q = compare_answers(detected, answer_key)
                    blank_sheet = is_blank_sheet(detected)
                    score = 0.0 if blank_sheet else round(correct * points_per_question, 2)

                    entry = roster[idx - 1] if idx - 1 < len(roster) else None
                    nome_oficial = entry.nome if entry else ""
                    matricula = entry.matricula if entry else ""
                    email = entry.email if entry else ""
                    estrategia = "Ordem da lista" if entry else "Sem aluno correspondente na lista"
                    situacao = "Faltou" if blank_sheet else "Presente"
                    row = {
                        "ordem_lista": idx,
                        "arquivo": page.source_name,
                        "pagina": page.page_label,
                        "nome_bruto": nome_oficial,
                        "nome_oficial": nome_oficial,
                        "matricula": matricula,
                        "email": email,
                        "confianca": 1.0 if entry else 0.0,
                        "estrategia": estrategia,
                        "situacao": situacao,
                        "acertos": 0 if blank_sheet else correct,
                        "total_questoes": questions,
                        "nota": score,
                        "respostas_detectadas": "".join(detected),
                    }
                    results.append(row)
                    detail = row.copy()
                    for q_num, (resp, stat) in enumerate(zip(detected, per_q), start=1):
                        detail[f"Q{q_num}_resp"] = resp
                        detail[f"Q{q_num}_status"] = stat
                        for j, letter in enumerate(LETTERS[:options]):
                            detail[f"Q{q_num}_{letter}"] = round(float(intensities[q_num - 1][j]), 4)
                    details.append(detail)
                except Exception as exc:
                    entry = roster[idx - 1] if idx - 1 < len(roster) else None
                    results.append(
                        {
                            "ordem_lista": idx,
                            "arquivo": page.source_name,
                            "pagina": page.page_label,
                            "nome_bruto": entry.nome if entry else re.sub(r"\.[^.]+$", "", page.source_name),
                            "nome_oficial": entry.nome if entry else "",
                            "matricula": entry.matricula if entry else "",
                            "email": entry.email if entry else "",
                            "confianca": 1.0 if entry else 0.0,
                            "estrategia": "Erro de leitura" if entry else "Erro / sem aluno correspondente",
                            "situacao": "Erro",
                            "acertos": None,
                            "total_questoes": questions,
                            "nota": None,
                            "respostas_detectadas": f"ERRO: {exc}",
                        }
                    )
                progress.progress(idx / len(all_pages))

            df_results = pd.DataFrame(results)
            df_details = pd.DataFrame(details)
            st.subheader("Resultado consolidado")
            st.dataframe(df_results, use_container_width=True)

            csv_bytes = df_results.to_csv(index=False).encode("utf-8-sig")
            xlsx_bytes = dataframe_to_xlsx_bytes(df_results)
            details_xlsx = dataframe_to_xlsx_bytes(df_details if not df_details.empty else pd.DataFrame())
            review_pdf = generate_review_report_pdf(df_results)
            zip_blob = build_result_zip([
                ("resultado_correcao.csv", csv_bytes),
                ("resultado_correcao.xlsx", xlsx_bytes),
                ("resultado_correcao_detalhado.xlsx", details_xlsx),
                ("relatorio_conferencia.pdf", review_pdf),
            ])

            c1, c2, c3, c4, c5 = st.columns(5)
            c1.download_button("Baixar CSV", data=csv_bytes, file_name="resultado_correcao.csv", mime="text/csv")
            c2.download_button("Baixar XLSX", data=xlsx_bytes, file_name="resultado_correcao.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            c3.download_button("Baixar detalhado", data=details_xlsx, file_name="resultado_correcao_detalhado.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            c4.download_button("Baixar relatório PDF", data=review_pdf, file_name="relatorio_conferencia.pdf", mime="application/pdf")
            c5.download_button("Baixar pacote ZIP", data=zip_blob, file_name="resultado_correcao_pacote.zip", mime="application/zip")

    with st.expander("Observações importantes"):
        st.markdown(
            """
            - Esta versão foi ajustada para provas com quatro cantos pretos na grade e barra preta horizontal acima do campo do nome. A associação do aluno, entretanto, não utiliza OCR.
            - A identificação do aluno é feita estritamente pela ordem da lista enviada em CSV/XLSX.
            - A aplicação foi desenvolvida tendo como base o arquivo baixado do SISTEMA ACADÊMICO e uma folha de respostas padrão, embora também possa ser utilizada com outro modelo de folha, desde que os parâmetros de leitura sejam devidamente ajustados.
            - O PDF dos gabaritos dos alunos deve ser enviado já em ordem alfabética, seguindo exatamente a mesma ordem da lista da turma.
            - A quantidade de páginas do PDF dos gabaritos deve corresponder exatamente à quantidade de alunos da lista. Por exemplo: se a turma possui 40 alunos, o PDF dos gabaritos deve conter 40 páginas.
            - Caso haja diferença entre a quantidade de folhas e a quantidade de alunos na lista, o sistema emitirá um aviso, mas manterá a associação sequencial entre páginas e alunos.
            - Para evitar divergências na associação sequencial, recomenda-se incluir também a folha em branco do aluno ausente no PDF final.
            - Uma alternativa prática é digitalizar a prova em branco do aluno que faltou, preferencialmente com melhoria de imagem ativada, por exemplo, utilizando o CamScanner.
            - Respostas em branco são identificadas como -. Marcações ambíguas são identificadas como \*.
            - Em caso de dúvidas, envie um e-mail para euberchaia@gmail.com.
            """
        )


if __name__ == "__main__":
    main()
