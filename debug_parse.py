import os, re, sys, decimal, traceback
from dotenv import load_dotenv
load_dotenv()
import statement_parser as sp

mask = lambda s: re.sub(r"\d", "9", repr(s))[:300]
Real = decimal.Decimal

def Checked(value="0", *a, **k):
    try:
        return Real(value, *a, **k)
    except decimal.InvalidOperation:
        print("BAD VALUE:", mask(value))
        raise

if hasattr(sp, "Decimal"):
    sp.Decimal = Checked

try:
    sp.parse_statement(sys.argv[1], os.environ["STATEMENT_PASSWORD"])
    print("parsed fine?!")
except Exception:
    tb = sys.exc_info()[2]
    for frame, lineno in traceback.walk_tb(tb):
        if "statement_parser" in frame.f_code.co_filename:
            print(f"\n{frame.f_code.co_name}() line {lineno}")
            for name, val in frame.f_locals.items():
                if name not in ("pdf", "page", "self") and not callable(val):
                    print(f"  {name} = {mask(val)}")
