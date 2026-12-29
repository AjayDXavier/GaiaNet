"""Optional Streamlit startup smoke check with deliberately unavailable CLIP dependencies."""
import builtins
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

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

    from google import genai
    mock_client = MagicMock()
    client = mock_client.return_value.__enter__.return_value
    model = MagicMock()
    model.name = "models/gemini-test-flash"
    model.supported_actions = ["generateContent"]
    client.models.list.return_value = [model]
    with patch.dict(os.environ, {"GEMINI_API_KEY":"", "GAIANET_GEMINI_MODEL":""}), patch("builtins.__import__", blocked), patch.object(genai, "Client", mock_client):
        app=AppTest.from_file(str(root/"app.py"),default_timeout=30).run()
        key_field = next(w for w in app.sidebar.text_input if w.label == "Gemini API Key")
        key_field.set_value("fake-test-key").run()
        assert not app.exception, [e.message for e in app.exception]
        mock_client.assert_not_called()
        check = next(w for w in app.sidebar.button if w.label == "Check Gemini access")
        check.click().run()
        assert not app.exception, [e.message for e in app.exception]
        chooser = next(w for w in app.sidebar.selectbox if w.label == "Gemini model")
        assert chooser.options == ["gemini-test-flash"], chooser.options
        chooser.set_value("gemini-test-flash").run()
        assert not app.exception, [e.message for e in app.exception]
        client.models.generate_content.assert_not_called()
        client.models.list.assert_called_once()
        key_field = next(w for w in app.sidebar.text_input if w.label == "Gemini API Key")
        key_field.set_value("different-fake-key").run()
        assert not app.exception, [e.message for e in app.exception]
        assert not app.sidebar.selectbox, "Old credential catalog remained visible"
    assert not app.exception, [e.message for e in app.exception]
    assert not attempts, attempts
    assert any(t.label=="Species Detection" for t in app.tabs)
    assert any(x.label=="Open 3D research atlas" for x in app.get("link_button"))
    print("Legacy Streamlit startup and mocked Gemini model selection verified with optional ML imports blocked.")


if __name__=="__main__":
    smoke()
