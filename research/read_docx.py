import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
import docx

doc = docx.Document(r'D:\descargas\Marco de Investigacion Gengar para Polybot.docx')
print('TOTAL_PARAGRAPHS:', len(doc.paragraphs))
print('TOTAL_TABLES:', len(doc.tables))
print('=' * 80)
for p in doc.paragraphs:
    t = p.text.strip()
    if t:
        print(t)

print('\n' + '=' * 80)
print('TABLES:')
for i, table in enumerate(doc.tables):
    print(f'\n--- Table {i+1} ---')
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        print(' | '.join(cells))
