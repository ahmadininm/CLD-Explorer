# CLD Explorer

**AI-assisted exploration and aggregation of Causal Loop Diagrams (CLDs)**

CLD Explorer is a Python-based research tool for exploring, comparing and selectively aggregating causal loop diagrams. It supports system dynamics and participatory systems mapping by helping researchers identify commonalities, differences and contradictions across stakeholder mental models while retaining the provenance of causal relationships.

**Online application:** [CLD Explorer](https://cldtest27.streamlit.app/)

## Research background

This software was developed in connection with the research manuscript:

> *Embracing complexity in estate regeneration: making mental models explicit with a novel CLD explorer.* Submitted to *System Dynamics Review* (2026).

The study investigates stakeholder perceptions of social housing estate regeneration in England. It draws on 38 interviews conducted in 2023, with a detailed analysis of 15 CLDs representing housing associations, residents and architects.

Rather than consolidating all perspectives into a single comprehensive model, the approach enables selective aggregation around a shared anchor variable, supporting the exploration of convergent and divergent perspectives while retaining stakeholder-specific causal links and polarities.

Although developed in the context of social housing, the software is intended to support CLD analysis across other research domains.

## Main features

- Import XMILE (`.xmile`, `.xml`) and Vensim (`.mdl`) model files, with local MDL-to-XMILE conversion where configured.
- Extract and store variables, causal links, polarities and stakeholder metadata in an SQLite database.
- Inspect and edit parsed causal links and perform structural checks.
- Identify potential variable merges using lexical similarity, optional semantic embeddings, alias history and one-hop causal context as a supporting signal.
- Review, reject, rename or confirm suggested merges using adjustable similarity thresholds.
- Generate interactive sub-diagrams around selected anchor variables at user-defined depths.
- Retain stakeholder attribution and identify conflicting link polarities.
- Detect and classify feedback loops and export Mermaid, HTML and, where configured, PNG/JPEG outputs.
- Optionally query selected CLDs using the Chat with Loops interface.

## Technical implementation

The application uses Python, Streamlit, SQLite, NetworkX, PyVis, pandas and NumPy. Optional OpenAI integration uses `text-embedding-3-small` for semantic similarity and `gpt-4o-mini` for natural-language queries based on extracted causal links and loop data.

### Run locally

Requires Python 3.10 or later. From the repository directory, after saving the application source as `app.py`:

```bash
python -m pip install streamlit pandas networkx pyvis numpy chardet openai playwright pillow
streamlit run app.py
```

For optional PNG/JPEG export, install Chromium:

```bash
python -m playwright install chromium
```

For local Vensim MDL conversion, install Node.js (18 or later) and provide compatible `xmutil.js` and `xmutil.wasm` files alongside the application or in `out/Release/`.

For optional OpenAI features, configure `OPENAI_API_KEY` as an environment variable or in Streamlit secrets. Never commit API keys to the repository. When enabled, these features send relevant variable labels or causal-link and loop data to the API; only use data that you are authorised to process in this way.

## Verification and limitations

The research included five synthetic verification scenarios and a comparison with manual aggregation. The software supports, rather than replaces, human judgement. Suggested merges and AI-generated interpretations should be reviewed against the source models. The similarity score is not a calibrated probability of conceptual equivalence, and LLM responses are not independent empirical evidence.

## Versioning and citation

CLD Explorer is actively developed. The application may receive refinements, bug fixes and additional functionality following the version described in the associated manuscript. For reproducible research, please record the software release or commit used in your analysis.

If you use CLD Explorer in academic work, please cite the associated manuscript and the software version used. Full bibliographic details and the DOI can be added following publication.

## Contact

**Software development, code and technical enquiries**

Dr Masoud Ahmadinia | Coventry University, UK  
Email: [ae4045@coventry.ac.uk](mailto:ae4045@coventry.ac.uk)

**Research, methodology and manuscript enquiries**

Dr Anna Pagani | King's College London, UK  
Email: [anna.pagani@kcl.ac.uk](mailto:anna.pagani@kcl.ac.uk)

Dr William (Billy) Schoenberg | isee systems  
Email: [bschoenberg@iseesystems.com](mailto:bschoenberg@iseesystems.com)

## Licence and data availability

Software reuse is subject to the licence agreed by the project team. The interview-derived CLDs and associated research data are not automatically covered by a software licence. Please contact the research team regarding data access and reuse permissions.
