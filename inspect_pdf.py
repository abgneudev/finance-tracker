import os, re, sys, pdfplumber
from dotenv import load_dotenv

load_dotenv()
path = sys.argv[1]
page_no = int(sys.argv[2]) if len(sys.argv) > 2 else 1

with pdfplumber.open(path, password=os.environ["STATEMENT_PASSWORD"]) as pdf:
    print("pages:", len(pdf.pages))
    page = pdf.pages[page_no - 1]
    for t in page.extract_tables():
        print("table header:", t[0] if t else None)
    print(f"\n--- page {page_no}, first 20 lines, digits masked ---")
    for line in (page.extract_text() or "").splitlines()[:20]:
        print(re.sub(r"\d", "9", line))
