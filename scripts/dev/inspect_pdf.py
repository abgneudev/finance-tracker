import re, sys, pdfplumber
from finance_tracker import config

config.load_env()
path = sys.argv[1]
page_no = int(sys.argv[2]) if len(sys.argv) > 2 else 1

with pdfplumber.open(path, password=config.statement_password()) as pdf:
    print("pages:", len(pdf.pages))
    page = pdf.pages[page_no - 1]
    for t in page.extract_tables():
        print("table header:", t[0] if t else None)
    print(f"\n--- page {page_no}, first 20 lines, digits masked ---")
    for line in (page.extract_text() or "").splitlines()[:20]:
        print(re.sub(r"\d", "9", line))
