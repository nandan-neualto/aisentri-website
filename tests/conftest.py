import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

# app.py opens its database when imported; keep that out of the website folder during tests.
os.environ.setdefault("SITE_DB", os.path.join(tempfile.mkdtemp(prefix="aisentri-site-"), "import.db"))
