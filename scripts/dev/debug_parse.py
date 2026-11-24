import re, sys, decimal, traceback
from finance_tracker import config

config.load_env()
from finance_tracker import convert
from finance_tracker.parsers import bank as sp

mask = lambda s: re.sub(r"\d", "9", repr(s))[:300]
Real = decimal.Decimal


def Checked(value="0", *a, **k):
    try:
        return Real(value, *a, **k)
    except decimal.InvalidOperation:
        print("BAD VALUE:", mask(value))
        raise


convert.Decimal = Checked  # the money helpers moved to convert.py

try:
    sp.parse_statement(sys.argv[1], config.statement_password())
    print("parsed fine?!")
except Exception:
    tb = sys.exc_info()[2]
    for frame, lineno in traceback.walk_tb(tb):
        if any(n in frame.f_code.co_filename for n in ("parsers/bank", "convert")):
            print(f"\n{frame.f_code.co_name}() line {lineno}")
            for name, val in frame.f_locals.items():
                if name not in ("pdf", "page", "self") and not callable(val):
                    print(f"  {name} = {mask(val)}")
