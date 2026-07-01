**Corretor de provas objetivas**  
   
 Aplicação em **Python/Streamlit** para correção automatizada de provas objetivas a partir de folhas de resposta digitalizadas.  
   
 Copyright (c) 2026 **Euber Chaia Cotta e Silva**.  
   
 **Objetivo**  
   
 Este projeto foi desenvolvido para apoiar o fluxo operacional de correção de provas objetivas, especialmente em cenários nos quais:  
- a lista da turma é enviada em **CSV** ou   **XLSX**;  
- o PDF dos gabaritos dos alunos é enviado **já em ordem alfabética**;  
- a associação entre aluno e prova é feita **pela ordem da lista**, sem uso de OCR para leitura do nome manuscrito;  
- a saída precisa ser exportada em **CSV**,   **XLSX**,   **XLSX detalhado**,   **PDF** ou   **ZIP**.  
 **Fluxo de uso**  
1. Envie a primeira folha da prova-modelo ou o gabarito do professor.  
2. Digite o gabarito correto.  
3. Envie a lista da turma em CSV ou XLSX.  
4. Envie o PDF único com os gabaritos dos alunos na mesma ordem da lista.  
5. Confira o resultado consolidado.  
6. Exporte o resultado em CSV, XLSX, XLSX detalhado, PDF ou ZIP.  
   
**Formato da lista**  
   
 Colunas aceitas:  
- nome  obrigatória;  
- matricula, matrícula, registro, ra, codigo, código ou id;  
- email, e-mail ou mail.  
   
 Exemplo:  
   
 nome,matricula,email  
   
  ANA MARIA DA SILVA SAURO,267004444,ana@exemplo.com  
   
  BRUNA AMANDA FARIA LIMA,267009999,bruna@exemplo.com  
   
**Observações operacionais**  
- Esta versão foi ajustada para provas com **quatro cantos pretos na grade** e   **barra preta horizontal acima do campo do nome**. A associação do aluno, entretanto,   **não utiliza OCR**.  
- A identificação do aluno é feita **estritamente pela ordem da lista enviada em CSV/XLSX**.  
- A aplicação foi desenvolvida tendo como base o **arquivo baixado d** **e um SISTEMA ACA** **D** **Ê** **MICO** ** **e uma   **folha de respostas padrão**, embora também possa ser utilizada com outro modelo de folha, desde que os parâmetros de leitura sejam devidamente ajustados.  
- O PDF dos gabaritos dos alunos deve ser enviado **já em ordem alfabética**, seguindo exatamente a mesma ordem da lista da turma.  
- A quantidade de páginas do PDF dos gabaritos deve corresponder exatamente à quantidade de alunos da lista. Por exemplo: se a turma possui **40 alunos**, o PDF dos gabaritos deve conter   **40 páginas**.  
- Caso haja diferença entre a quantidade de folhas e a quantidade de alunos na lista, o sistema emitirá um aviso, mas manterá a associação sequencial entre páginas e alunos.  
- Para evitar divergências na associação sequencial, recomenda-se incluir também a folha em branco do aluno ausente no PDF final.  
- Uma alternativa prática é **digitalizar a prova em branco** do aluno que faltou, preferencialmente com melhoria de imagem ativada, por exemplo, utilizando o CamScanner.  
- Respostas em branco são identificadas como -. Marcações ambíguas são identificadas como *****.  
- Em caso de dúvidas, envie um e-mail para euberchaia@gmail.com.  
   
   
**Regra de falta**  
   
 Se uma folha vier com o gabarito totalmente em branco, o sistema classifica o aluno como Faltou. Nessa situação, a saída marca:  
- situacao = Faltou;  
- acertos = 0;  
- nota = 0.0.  
   
 Essa regra vale quando todas as questões forem detectadas como em branco (-).  
 **Observação sobre CSV**  
- O sistema aceita CSV com uma primeira linha de título antes do cabeçalho, por exemplo: Arquivo alunos matriculados.  
- Cabeçalhos como Registro; Nome; Email também são aceitos.  
- Se o arquivo vier do Excel, tanto CSV em ANSI/Windows-1252 quanto UTF-8 devem funcionar.  
   
**Instalação e execução local**  
   
 python -m venv .venv  
   
  source .venv/bin/activate  
   
  pip install -r requirements.txt  
   
  streamlit run app.py  
   
    
   
 No Windows, a ativação do ambiente virtual pode ser feita com:  
   
 .venv\Scripts\activate  
   
    
 **Dependências**  
   
 As dependências Python estão listadas em requirements.txt.  
   
 Observação: a biblioteca pytesseract está prevista como dependência Python. O uso principal da aplicação não depende da associação do aluno por OCR, mas a instalação local do Tesseract pode ser necessária caso sejam utilizadas rotinas adicionais de OCR.  
   
**A** **rquivos de exemplo**  
   
A pasta `exemplos/` contém arquivos fictícios para demonstração do funcionamento da aplicação:  
   
- `gabarito_modelo.docx`: modelo editável da folha de respostas;  
- `gabarito_modelo.pdf`: versão em PDF para uso direto na aplicação;  
- `lista_turma_exemplo.csv`: lista fictícia de alunos no formato compatível com SISTEMAS UNIVERSITÁRIOS;  
- `folhas_respostas_alunos_exemplo.pdf`: PDF com 22 folhas de respostas, seguindo a mesma ordem da lista.  
   
Os arquivos são meramente demonstrativos e não contêm dados reais de alunos, professores ou instituições.  
   
**Licença**  
   
 Este projeto utiliza licença própria de uso permissivo, permitindo uso, cópia, modificação e distribuição, desde que seja mantida a referência ao autor original: **Euber Chaia Cotta e Silva**.  
   
 Consulte o arquivo [LICENSE.md para os termos completos.](LICENSE.md "LICENSE.md")  
# corretor-provas
