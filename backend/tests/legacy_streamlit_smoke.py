"""Optional Streamlit startup smoke check with deliberately unavailable CLIP dependencies."""
import builtins
import os
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


def smoke():
    root=Path(__file__).resolve().parents[2]
    original_import=builtins.__import__
    attempts=[]

    def blocked(name,*args,**kwargs):
        if name.split(".")[0] in {"torch","transformers"}:
            attempts.append(name)
            raise ImportError("Simulated Windows native-library block")
        return original_import(name,*args,**kwargs)

    with patch.dict(os.environ, {"GEMINI_API_KEY":""}), patch("builtins.__import__", blocked):
        app=AppTest.from_file(str(root/"app.py"),default_timeout=30).run()
    assert not app.exception, [e.message for e in app.exception]
    assert not attempts, attempts
    assert any(t.label=="Species Detection" for t in app.tabs)
    assert any(x.label=="Open 3D research atlas" for x in app.get("link_button"))
    print("Legacy Streamlit startup verified with optional ML imports blocked.")


if __name__=="__main__":
    smoke()
