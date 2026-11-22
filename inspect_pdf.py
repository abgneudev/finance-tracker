"""Print the LAYOUT of a statement PDF with every personal detail masked.

Letters become x/X and digits become 9, except a short list of common
column-header words. Safe to paste into a chat.

    python inspect_layout.py data/raw/<file>.pdf
"""
import os
import re
import sys
from collections import Counter

import pdfplumber
from dotenv import load_dotenv

KEEP = {
    "s", "no", "no.", "sr", "sl", "date", "value", "txn", "transaction", "tran", "posted",
    "narration", "remarks", "particulars", "description", "details",
    "cheque", "chq", "chq.", "ref", "ref.", "reference", "number", "id",
    "withdrawal", "withdrawals", "deposit", "deposits", "debit", "credit", "dr", "cr",
    "amount", "amt", "(inr)", "inr", "balance", "opening", "closing", "total",
    "statement", "account", "period", "from", "to", "page", "of", "for", "in", "the",
    "upi", "bil", "inft", "inf", "neft", "imps", "atd", "rtgs", "ach", "nach", "mmt",
}


def mask(text):
    out = []
    for token in re.split(r"(\s+|/)", text or ""):
        if token.lower().strip(":,") in KEEP:
            out.append(token)
        else:
            token = re.sub(r"[A-Z]", "X", token)
            token = re.sub(r"[a-z]", "x", token)
            out.append(re.sub(r"[0-9]", "9", token))
    return "".join(out)


def main(path):
    with pdfplumber.open(path, password=os.environ["STATEMENT_PASSWORD"]) as pdf:
        print(f"pages: {len(pdf.pages)}")
        for i, page in enumerate(pdf.pages[:2]):
            print(f"\n===== page {i}  width={page.width:.0f} height={page.height:.0f}")

            tables = page.extract_tables()
            print(f"auto tables: {len(tables)}")
            for t in tables:
                cols = len(t[0]) if t else 0
                print(f"  {len(t)} rows x {cols} cols, first row: {[mask(c) for c in t[0]] if t else None}")

            boxes = sorted({(round(r['x0']), round(r['x1']), round(r['top']), round(r['bottom']))
                            for r in page.rects})
            print(f"rects ({len(boxes)}), first 15 as (x0, x1, top, bottom): {boxes[:15]}")

            h = [l for l in page.lines if abs(l["top"] - l["bottom"]) < 0.5]
            v = [l for l in page.lines if abs(l["x0"] - l["x1"]) < 0.5]
            print(f"horizontal lines: {len(h)}, at tops: {sorted(Counter(round(l['top']) for l in h))[:30]}")
            print(f"vertical lines: {len(v)}, at x: {sorted(Counter(round(l['x0']) for l in v))}")

            if i == 0:
                print("\n--- page 0 text, masked (first 30 lines) ---")
                for line in (page.extract_text() or "").splitlines()[:30]:
                    print(mask(line))

            words = page.extract_words()
            anchor = next((w for w in words if w["text"].lower() == "balance"), None)
            start = anchor["top"] - 20 if anchor else 0
            print(f"\n--- page {i} words near the table top: x0 x1 top text ---")
            shown = 0
            for w in words:
                if start <= w["top"] <= start + 160:
                    print(f'{w["x0"]:6.1f} {w["x1"]:6.1f} {w["top"]:6.1f}  {mask(w["text"])}')
                    shown += 1
                    if shown >= 70:
                        break


if __name__ == "__main__":
    load_dotenv()
    main(sys.argv[1])   