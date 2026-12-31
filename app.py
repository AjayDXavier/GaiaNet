import os
import io
import json
import hashlib
import re
from datetime import datetime
from typing import List, Dict
from urllib.parse import urlencode

import streamlit as st
st.set_page_config(page_title="GaiaNet — Gemini Hybrid Mode", layout="wide")
from PIL import Image
import pandas as pd
import matplotlib.pyplot as plt

# ================= CUSTOM CSS FOR UI ENHANCEMENT ====================
# ===================== DARK MODE (GLOBAL) ======================
st.markdown("""
<style>
/* Main layout background */
body, .main, .block-container { 
    background-color: #1b1b1b !important; 
    color: #e0e0e0 !important;
}

/* Card styling */
.card {
    background-color: #262626 !important;
    padding: 22px;
    border-radius: 12px;
    box-shadow: 0 4px 12px rgba(0,0,0,0.45);
    margin-bottom: 20px;
}

/* Section headers */
.section-header {
    font-size: 28px; 
    font-weight: 700;
    padding-bottom: 6px;
    border-bottom: 2px solid #444;
    margin-bottom: 15px;
    color: #f3f3f3;
}

/* Buttons */
.stButton>button {
    background-color: #3a6df0 !important;
    color: #ffffff !important;
    border-radius: 8px;
    padding: 10px 20px;
    font-weight: 600;
    border: none;
}

.stButton>button:hover {
    background-color: #2c56cc !important;
}

/* File uploader */
.css-1n76uvr, .stFileUploader {
    background-color: #2a2a2a !important;
    border-radius: 10px;
    padding: 10px;
}

/* Text inputs */
.stTextInput>div>div>input {
    background-color: #2a2a2a !important;
    color: #f0f0f0 !important;
}

/* DataFrames */
.dataframe, .stDataFrame {
    color: #ffffff !important;
}

/* JSON box */
.stJson {
    background-color: #262626 !important;
    padding: 15px;
    border-radius: 10px;
}

/* Tabs */
.stTabs [role="tab"] {
    background-color: #2a2a2a !important;
    color: #cccccc !important;
    padding: 8px 14px;
    border-radius: 6px;
}

.stTabs [role="tab"][aria-selected="true"] {
    background-color: #3a3a3a !important;
    color: #ffffff !important;
}

/* Chart background */
.stPlotlyChart, .stAltairChart, .stPyplotChart {
    background-color: #1b1b1b !important;
}

/* Titles */
h1, h2, h3, h4, h5, h6 {
    color: #f5f5f5 !important;
}

</style>
""", unsafe_allow_html=True)

# Gemini SDK import
try:
    from google import genai
    from google.genai import types
    HAS_GEMINI = True
except Exception:
    HAS_GEMINI = False


# SDK versions may use either HTTPX or HTTPX2 as their transport.
TRANSPORT_ERRORS = (TimeoutError, OSError)
try:
    from httpx import RequestError as HttpxRequestError
    TRANSPORT_ERRORS += (HttpxRequestError,)
except ImportError:
    pass
try:
    from httpx2 import RequestError as Httpx2RequestError
    TRANSPORT_ERRORS += (Httpx2RequestError,)
except ImportError:
    pass


def model_error_message(exc):
    # Never render provider exception text: it may disclose credentials or URLs.
    code = getattr(exc, "code", None)
    if (isinstance(code, int) or isinstance(code, str)) and str(code).isdigit():
        code = int(code)
    else:
        code = None
    if code in (401, 403):
        return f"Gemini HTTP {code}: authentication or access denied. Verify your Gemini API key and project permissions locally."
    if code == 400:
        return "Gemini HTTP 400: request rejected. Verify the API key, model ID and supported input/output formats."
    if code == 404:
        return "Gemini HTTP 404: model or endpoint not found. Check Gemini access and select an available model."
    if code == 429:
        return "Gemini HTTP 429: quota or rate limit reached. Check your project's usage, quota and billing settings."
    if code is not None and 500 <= code <= 599:
        return f"Gemini HTTP {code}: provider service error. Try again later."
    if isinstance(exc, TRANSPORT_ERRORS):
        return "Gemini connection failed. Check local internet access, proxy and provider availability."
    return "Gemini request failed before a usable response was received. Check local SDK installation and configuration."


def list_gemini_models(api_key):
    # Listing is metadata only, never sends the user's image or requests inference.
    with genai.Client(api_key=api_key, vertexai=False) as client:
        return available_generation_models(client.models.list())


def available_generation_models(models):
    names = set()
    for model in models:
        name = (getattr(model, "name", None) or "").removeprefix("models/")
        actions = getattr(model, "supported_actions", None) or []
        if (re.fullmatch(r"gemini-[a-zA-Z0-9_.-]{1,120}", name)
                and any(str(action).lower() == "generatecontent" for action in actions)):
            names.add(name)
    return sorted(names)


# =========================================================
# STREAMLIT CONFIG
# =========================================================

st.title("🌍 GaiaNet — Biodiversity AI Platform (Gemini Hybrid Mode)")
st.write("Upload an image → get species detection → forecast population → ecosystem modeling → recommendations.")




# =========================================================
# SIDEBAR — API KEY
# =========================================================
st.sidebar.header("Research workspace")
st.sidebar.link_button("Open GaiaNet 2.0 research studio", "http://127.0.0.1:8000/research/studio", use_container_width=True)
st.sidebar.link_button("Open 3D research atlas", "http://127.0.0.1:8000/research/atlas", use_container_width=True)
st.sidebar.caption("Start the GaiaNet backend locally first. Enter the operator token in the atlas, not here.")
st.sidebar.header("Configuration")

api_key = st.sidebar.text_input("Gemini API Key", type="password")
GEMINI_KEY = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
# Keep catalog and result state isolated between credentials. Never display or
# persist the key or include it in logs.
gemini_scope = hashlib.sha256(GEMINI_KEY.encode()).hexdigest() if GEMINI_KEY else None
if st.session_state.get("gemini_scope") != gemini_scope:
    for field in ("gemini_catalog", "gemini_catalog_error", "gemini_model_choice"):
        st.session_state.pop(field, None)
    st.session_state["gemini_scope"] = gemini_scope

if not HAS_GEMINI:
    st.sidebar.warning("Google GenAI SDK unavailable. Install requirements-legacy.txt and restart.")
elif GEMINI_KEY:
    st.sidebar.caption("Key configured locally; access and quota are not yet verified.")
else:
    st.sidebar.info("Enter a Gemini API key to access cloud identification. CLIP is optional.")

if st.sidebar.button("Check Gemini access", disabled=not (HAS_GEMINI and GEMINI_KEY)):
    st.session_state.pop("gemini_catalog", None)
    st.session_state.pop("gemini_catalog_error", None)
    st.session_state.pop("gemini_model_choice", None)
    try:
        with st.spinner("Checking available Gemini models..."):
            st.session_state["gemini_catalog"] = list_gemini_models(GEMINI_KEY)
    except Exception as exc:
        st.session_state["gemini_catalog_error"] = model_error_message(exc)

if st.session_state.get("gemini_catalog_error"):
    st.sidebar.warning(st.session_state["gemini_catalog_error"])
catalog = st.session_state.get("gemini_catalog")
if catalog:
    st.sidebar.success(f"Model listing succeeded: {len(catalog)} generateContent models.")
    default_model = os.getenv("GAIANET_GEMINI_MODEL", "").strip().removeprefix("models/")
    GEMINI_MODEL = st.sidebar.selectbox("Gemini model", catalog,
        index=catalog.index(default_model) if default_model in catalog else None,
        placeholder="Choose a model", key="gemini_model_choice") or ""
    st.sidebar.caption("Listing does not verify inference quota or image/JSON support. Choose a multimodal text-output model.")
else:
    if catalog == []:
        st.sidebar.warning("No Gemini generateContent models were listed for this key.")
    GEMINI_MODEL = st.sidebar.text_input("Gemini model ID (optional manual override)",
        value=os.getenv("GAIANET_GEMINI_MODEL", "").strip(),
        placeholder="Check access to discover models").strip().removeprefix("models/")
GEMINI_READY = bool(HAS_GEMINI and GEMINI_KEY and GEMINI_MODEL)


# =========================================================
# UTILITY HELPERS
# =========================================================
def image_to_bytes(img):
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def atlas_candidate_url(value):
    # Only a canonical binomial is handed off, not keys, confidence, image,
    # notes, coordinates or model output. The fragment is not sent to FastAPI.
    if not isinstance(value, str):
        return None
    parts = value.split()
    if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z][A-Za-z-]{0,79}", part) for part in parts):
        return None
    name = f"{parts[0].capitalize()} {parts[1].lower()}"
    if len(name) > 160:
        return None
    return "http://127.0.0.1:8000/research/atlas#" + urlencode({"candidate": name})


def safe_json_parse(text):
    try:
        return json.loads(text)
    except:
        try:
            s = text.find("{")
            e = text.rfind("}")
            if s != -1 and e != -1:
                return json.loads(text[s:e+1])
        except:
            return None
    return None


# =========================================================
# CLIP FALLBACK MODEL
# =========================================================
@st.cache_resource
def load_clip():
    # A native dependency can be unavailable or blocked by an OS policy.
    # Do not import Transformers/PyTorch at app startup or cache failures.
    from transformers import pipeline
    return pipeline("zero-shot-image-classification", model="openai/clip-vit-base-patch32")


def model_failure(message):
    return {"raw": None, "parsed": None, "error": message}


def clip_species_analysis(img, labels):
    try:
        classifier = load_clip()
        predictions = classifier(img, candidate_labels=labels)
        top = predictions[0]
        # Zero-shot ranking among a limited set is not verified species identification.
        return {"parsed": {
            "species_detected": [{"common_name": top["label"], "scientific_name": "",
                                 "confidence": "unverified candidate ranking"}],
            "count": None,
            "habitat_type": "Unknown",
            "observations": "CLIP ranks the provided labels only; the true species may be absent.",
            "recommendation_summary": "Verify the image and taxon independently."
        }, "raw": predictions}
    except Exception:
        return model_failure("Local CLIP is unavailable. Its model or native dependencies may be missing or blocked by Windows Application Control. The research workspace and other dashboard features remain available.")


def safe_model_request(fn, *args):
    try:
        result = fn(*args)
        if not isinstance(result, dict):
            return model_failure("The model returned an unexpected response.")
        return result
    except Exception as exc:
        return model_failure(model_error_message(exc))


def generate_gemini_json(prompt, image_bytes=None):
    if not GEMINI_READY:
        return model_failure("Configure your Gemini API key and choose a model in the sidebar.")
    contents = prompt
    if image_bytes is not None:
        contents = [prompt, types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg")]
    with genai.Client(api_key=GEMINI_KEY, vertexai=False) as client:
        result = client.models.generate_content(
            model=GEMINI_MODEL, contents=contents,
            config=types.GenerateContentConfig(temperature=0.1, top_p=0.9,
                                               response_mime_type="application/json"),
        )
    raw = result.text
    if not raw:
        return model_failure("Gemini returned no text. The response may have been blocked or the selected model may not support this request.")
    parsed = safe_json_parse(raw)
    if not isinstance(parsed, dict):
        return model_failure("Gemini did not return a usable JSON object. Choose a compatible text-output model.")
    return {"raw": raw, "parsed": parsed}


# =========================================================
# GEMINI FUNCTIONS — SAFE (no f-string braces)
# =========================================================

# ---------- Species Detection ----------
def gemini_species_analysis(image_bytes):
    if not GEMINI_READY:
        return {"raw": None, "parsed": None, "error": "Gemini unavailable"}

    prompt = """
You are a wildlife biologist. Analyze the image and return ONLY JSON in this structure:

{
  "species_detected": [
    {"common_name": "...", "scientific_name": "...", "confidence": "high|medium|low"}
  ],
  "count": 0,
  "habitat_type": "...",
  "observations": "...",
  "recommendation_summary": "..."
}
"""

    return generate_gemini_json(prompt, image_bytes)


# ---------- Population Forecast ----------
def gemini_population_forecast(species_name, history_list):
    if not GEMINI_READY:
        return {"raw": None, "parsed": None, "error": "Gemini unavailable"}

    csv_data = "date,count\n" + "\n".join(
        f"{r['date']},{r['count']}" for r in history_list
    )

    prompt = """
You are an ecologist. Given species NAME_HERE and historical monthly counts:

CSV_DATA_HERE

Return ONLY JSON:

{
  "forecast": [
    {"month": "...", "population": 0, "confidence": "high|medium|low"}
  ],
  "risk_level": "Low|Medium|High|Critical",
  "reasoning": "..."
}
"""
    prompt = prompt.replace("NAME_HERE", species_name)
    prompt = prompt.replace("CSV_DATA_HERE", csv_data)

    return generate_gemini_json(prompt)


# ---------- Ecosystem Modeling ----------
def gemini_ecosystem_model(species_list, context=""):
    if not GEMINI_READY:
        return {"raw": None, "parsed": None, "error": "Gemini unavailable"}

    species_csv = ", ".join(species_list)
    first_species = species_list[0] if species_list else "unknown species"

    prompt = """
You are an ecosystem modeler.
Species: SPECIES_LIST
Context: CONTEXT_INFO

Return ONLY JSON:

{
  "keystone_species": ["..."],
  "interaction_graph": {
    "species": ["interaction1", "interaction2"]
  },
  "health_score": 0,
  "collapse_risk": "Low|Medium|High|Critical",
  "simulate": {
    "decline_30pct": {
      "focal_species": "FSP",
      "affected_species": {
        "speciesA": 0,
        "speciesB": 0
      }
    }
  }
}
"""

    prompt = prompt.replace("SPECIES_LIST", species_csv)
    prompt = prompt.replace("CONTEXT_INFO", context)
    prompt = prompt.replace("FSP", first_species)

    return generate_gemini_json(prompt)


# ---------- Recommendations ----------
def gemini_recommendations(species, status, eco_summary):
    if not GEMINI_READY:
        return {"raw": None, "parsed": None, "error": "Gemini unavailable"}

    eco_json = json.dumps(eco_summary)

    prompt = """
You are a conservation planner.

Given:
Species: SPECIES_NAME
Status: SPECIES_STATUS
Ecosystem Summary: ECO_SUMMARY

Return ONLY JSON:

{
  "recommended_actions": [
    {"action": "...", "impact": 0.0, "urgency": "...", "cost_estimate": "..."}
  ],
  "rationale": "..."
}
"""

    prompt = prompt.replace("SPECIES_NAME", species)
    prompt = prompt.replace("SPECIES_STATUS", status)
    prompt = prompt.replace("ECO_SUMMARY", eco_json)

    return generate_gemini_json(prompt)


# =========================================================
# TABS
# =========================================================
tabs = st.tabs(["Home", "Species Detection", "Forecast", "Ecosystem", "Recommendations", "Raw JSON"])


# =========================================================
# 0) HOME PAGE TAB
# =========================================================
with tabs[0]:
    st.markdown("<div class='section-header'>🌍 Welcome to GaiaNet</div>", unsafe_allow_html=True)

    st.markdown("""
    <div class='card'>
    <h3>What is GaiaNet?</h3>
    <p style='font-size:17px;'>
    GaiaNet is an AI-powered biodiversity monitoring platform built using Google Gemini.
    It helps conservationists, researchers, and policymakers understand ecosystem conditions
    through intelligent analysis of wildlife images and ecological data.
    </p>

    <h3>✨ Key Features</h3>
    <ul style='font-size:17px;'>
        <li><b>Species Detection:</b> Upload a wildlife image to detect species and habitat type.</li>
        <li><b>Population Forecasting:</b> Predict future population health using Gemini reasoning.</li>
        <li><b>Ecosystem Modeling:</b> Build interaction networks and assess collapse risk.</li>
        <li><b>Conservation Recommendations:</b> Get ranked interventions for maximum impact.</li>
        <li><b>AI Reasoning:</b> All insights are explained with ecological logic and structured JSON.</li>
    </ul>

    <h3>📌 How to Use</h3>
    <ol style='font-size:17px;'>
        <li>Go to <b>Species Detection</b> and upload a wildlife image.</li>
        <li>Review detected species and auto-generated ecosystem info.</li>
        <li>Check <b>Forecast</b> for trends and <b>Ecosystem</b> for stability assessment.</li>
        <li>See <b>Recommendations</b> for actionable ideas.</li>
    </ol>

    <p style='font-size:17px;'>GaiaNet is built for the <b>SEED Hackathon</b> to showcase the future of AI-driven conservation.</p>
    </div>
    """, unsafe_allow_html=True)

    st.subheader("Research data and evidence")
    st.link_button("Open local research atlas", "http://127.0.0.1:8000/research/atlas")
    st.caption("Explore the verified GBIF ingestion, spatial grid, IUCN evidence, NASA POWER weather context, and aggregate reports. This workspace runs separately from the original AI dashboard.")
    st.info("Legacy AI outputs and simulations are exploratory, not validated ecological forecasts. Conservation reference data requires appropriate permission.")

    # Preserve a BigQuery connectivity check without an automatic raw WDPA query.
    table_id = os.getenv("GAIANET_BIGQUERY_TABLE", "").strip()
    if table_id and st.button("Check configured BigQuery table metadata"):
        try:
            from google.cloud import bigquery
            table = bigquery.Client().get_table(table_id)
            st.success("Configured table is reachable. No table rows retrieved.")
        except Exception:
            st.warning("Could not check the configured table. Verify application credentials and permissions locally.")
    elif not table_id:
        st.caption("Optional: set GAIANET_BIGQUERY_TABLE to an authorized table for a metadata-only connectivity check.")




# =========================================================
# 1) SPECIES DETECTION TAB
# =========================================================
with tabs[1]:
    st.markdown("<div class='section-header'>🦜 Species Detection</div>", unsafe_allow_html=True)

    colA, colB = st.columns([1, 2])
    with colA:
        uploaded = st.file_uploader("📤 Upload wildlife image", type=["jpg", "jpeg", "png"])
        history_csv = st.file_uploader("📊 Optional: Population History CSV", type=["csv"])
        method = st.radio("Identification method", ["Gemini (cloud)", "CLIP (local)"],
                          index=0 if HAS_GEMINI and GEMINI_KEY else 1)
        if method == "CLIP (local)":
            st.caption("Optional local model: first use may download model weights. Results rank candidate labels, not verified species.")
            label_text = st.text_input("Candidate labels (comma separated)", "bear, lion, tiger, wolf, elephant, deer, bird, dog, cat, reptile, insect, other")
        else:
            st.caption("Gemini sends the uploaded image to the configured external model only when you request identification. Use an image you are permitted to share.")
            label_text = ""
        run = st.button("Run species identification", disabled=uploaded is None)

    with colB:
        if uploaded:
            image_data = uploaded.getvalue()
            selection = (hashlib.sha256(image_data).hexdigest(), method, label_text,
                         gemini_scope, GEMINI_MODEL)
            if st.session_state.get("identification_selection") != selection:
                for key in ("analysis", "forecast", "ecosystem", "recs", "history"):
                    st.session_state.pop(key, None)
                st.session_state["identification_selection"] = selection
            try:
                if len(image_data) > 12 * 1024 * 1024:
                    raise ValueError("Image too large")
                img = Image.open(io.BytesIO(image_data))
                if img.width * img.height > 20_000_000:
                    raise ValueError("Image dimensions too large")
                img = img.convert("RGB")
                st.image(img, width=450, caption="Uploaded Image")
            except Exception:
                img = None
                st.warning("Choose a valid JPEG or PNG, up to 12 MB and 20 megapixels.")
            if run and img is not None:
                for key in ("forecast", "ecosystem", "recs", "history"):
                    st.session_state.pop(key, None)
                if method == "Gemini (cloud)":
                    if not GEMINI_READY:
                        analysis = model_failure("Configure a Gemini API key and choose a model in the sidebar first.")
                    else:
                        with st.spinner("Analyzing image with Gemini..."):
                            analysis = safe_model_request(gemini_species_analysis, image_to_bytes(img))
                else:
                    labels = list(dict.fromkeys(label.strip() for label in label_text.split(",") if label.strip()))
                    if not 2 <= len(labels) <= 30 or any(len(label) > 80 for label in labels):
                        analysis = model_failure("Enter 2–30 distinct candidate labels, each at most 80 characters.")
                    else:
                        with st.spinner("Loading optional CLIP model and ranking candidates..."):
                            analysis = clip_species_analysis(img, labels)
                st.session_state["analysis"] = analysis

            analysis = st.session_state.get("analysis", {})
            parsed = analysis.get("parsed")
            reported = parsed.get("species_detected") if isinstance(parsed, dict) else None
            if analysis.get("error"):
                st.warning(analysis["error"])
            elif isinstance(reported, list) and reported and isinstance(reported[0], dict):
                species = reported[0]
                st.subheader("Identification candidate")
                st.write("Common name:", species.get("common_name") or "Unreported")
                st.write("Scientific name:", species.get("scientific_name") or "Unverified")
                st.write("Model confidence:", species.get("confidence") or "Unreported")
                st.write("Habitat:", parsed.get("habitat_type") or "Unreported")
                st.write("Notes:", parsed.get("observations") or "Unreported")
                st.caption("Model output is exploratory. Confirm the taxon independently before research use.")
                atlas_url = atlas_candidate_url(species.get("scientific_name"))
                if atlas_url:
                    st.link_button("Explore candidate in research atlas", atlas_url, use_container_width=True)
                    st.caption("Only the suggested scientific name is passed. Enter the atlas operator token there, then explicitly search local imports or request global IUCN evidence.")
                else:
                    st.caption("A canonical scientific binomial is needed to hand this candidate to the research atlas.")

                if history_csv and GEMINI_READY and st.button("Run optional exploratory analyses"):
                    try:
                        df = pd.read_csv(history_csv, parse_dates=["date"])
                        if df.empty or len(df) > 1000 or df["date"].isna().any():
                            raise ValueError("Invalid history")
                        counts = pd.to_numeric(df["count"], errors="raise")
                        if counts.isna().any() or (counts < 0).any() or (counts % 1 != 0).any():
                            raise ValueError("Invalid counts")
                        history = [{"date":row["date"].strftime("%Y-%m-%d"),"count":int(count)}
                                   for (_,row),count in zip(df.iterrows(),counts)]
                        common_name = str(species.get("common_name") or "unverified candidate")
                        st.session_state["history"] = df
                        st.session_state["forecast"] = safe_model_request(gemini_population_forecast,common_name,history)
                        st.session_state["ecosystem"] = safe_model_request(gemini_ecosystem_model,[common_name])
                        ecosystem = st.session_state["ecosystem"].get("parsed")
                        if ecosystem is not None:
                            st.session_state["recs"] = safe_model_request(gemini_recommendations,common_name,"Unverified",ecosystem)
                        st.caption("Explore model output in the other tabs. These are not validated ecological forecasts.")
                    except Exception:
                        st.warning("Invalid population history. Provide date and nonnegative integer count columns (at most 1,000 rows).")
                elif not history_csv:
                    st.caption("For optional population analysis, provide your own history CSV. No artificial counts are generated.")
            elif analysis:
                st.warning("No usable species candidate was returned.")
            elif img is not None:
                st.info("Choose an identification method and click Run species identification.")
        else:
            for key in ("analysis", "forecast", "ecosystem", "recs", "history", "identification_selection"):
                st.session_state.pop(key, None)
            st.info("Upload an image to begin analysis.")


# =========================================================
# 2) FORECAST TAB
# =========================================================
with tabs[2]:
    st.markdown("<div class='section-header'>📈 Population Forecast</div>", unsafe_allow_html=True)

    if "forecast" in st.session_state:
        parsed = st.session_state["forecast"]["parsed"]

        st.markdown("<div class='card'>", unsafe_allow_html=True)
        st.subheader("🔮 Forecast Summary")
        st.json(parsed)
        st.markdown("</div>", unsafe_allow_html=True)

        if parsed and "forecast" in parsed:
            df = pd.DataFrame(parsed["forecast"])

            st.markdown("<div class='card'>", unsafe_allow_html=True)
            st.subheader("📉 Population Trend Visualization")

            fig, ax = plt.subplots(figsize=(6, 3))  # Smaller width and height
            ax.plot(pd.to_datetime(df["month"]), df["population"],marker="o", linewidth=2,markersize=6)
            ax.set_title("Population Forecast",fontsize=14)
            ax.set_ylabel("Population",fontsize=12)
            ax.grid(alpha=0.3)
            plt.tight_layout()
            st.pyplot(fig)
            st.markdown("</div>", unsafe_allow_html=True)
            st.markdown("</div>", unsafe_allow_html=True)
    else:
        st.info("Run detection to generate forecast data.")



# =========================================================
# 3) ECOSYSTEM TAB
# =========================================================
with tabs[3]:
    st.markdown("<div class='section-header'>🕸 Ecosystem Modeling</div>", unsafe_allow_html=True)

    if "ecosystem" in st.session_state:
        st.markdown("<div class='card'>", unsafe_allow_html=True)
        st.subheader("🌿 Ecosystem Stability Model")
        st.json(st.session_state["ecosystem"]["parsed"])
        st.markdown("</div>", unsafe_allow_html=True)
    else:
        st.info("No ecosystem model available yet.")



# =========================================================
# 4) RECOMMENDATIONS TAB
# =========================================================
with tabs[4]:
    st.markdown("<div class='section-header'>🛠 Conservation Recommendations</div>", unsafe_allow_html=True)

    if "recs" in st.session_state:
        st.markdown("<div class='card'>", unsafe_allow_html=True)
        st.subheader("🌱 Recommended Actions")
        st.json(st.session_state["recs"]["parsed"])
        st.markdown("</div>", unsafe_allow_html=True)
    else:
        st.info("No recommendations generated yet.")




# =========================================================
# 5) RAW JSON TAB
# =========================================================
with tabs[5]:
    st.header("Debug: Raw Model Output")
    st.subheader("Species Detection Raw Output:")
    st.json(st.session_state.get("analysis"))

    st.subheader("Forecast Raw Output:")
    st.json(st.session_state.get("forecast"))

    st.subheader("Ecosystem Raw Output:")
    st.json(st.session_state.get("ecosystem"))

    st.subheader("Recommendations Raw Output:")
    st.json(st.session_state.get("recs"))

