# CLD Explorer

**Local exploration and selective aggregation of Causal Loop Diagrams (CLDs)**

CLD Explorer is a Python-based research tool for exploring, comparing and selectively aggregating causal loop diagrams. It supports system dynamics and participatory systems mapping by helping researchers identify commonalities, differences and contradictions across stakeholder mental models while retaining the provenance of causal relationships.

**Version:** v28.1 Local  
**Source repository:** [CLD Explorer](https://github.com/ahmadininm/CLD-Explorer)  
**Deployment:** Runs on the user’s own computer, with no hosted application, external AI service or API key required.

## Research background

This software was developed in connection with the research manuscript:

> *Embracing complexity in estate regeneration: making mental models explicit with a novel CLD explorer.* Submitted to *System Dynamics Review* (2026).

The study investigates stakeholder perceptions of social housing estate regeneration in England. It draws on 38 interviews conducted in 2023, with a detailed analysis of 15 CLDs representing housing associations, residents and architects.

Rather than consolidating all perspectives into a single comprehensive model, the approach enables selective aggregation around a shared anchor variable, supporting the exploration of convergent and divergent perspectives while retaining stakeholder-specific causal links and polarities.

Although developed in the context of social housing, the software is intended to support CLD analysis across other research domains.

## Main features

- Import XMILE (`.xmile`, `.xml`) files and, with the optional authorised converter, Vensim (`.mdl`) files.
- Extract and store variables, causal links, polarities and stakeholder metadata in a temporary, session-specific local SQLite database.
- Inspect and edit causal links, perform local structural checks and export Mermaid graph code.
- Identify potential variable merges using lexical NLP, synonym rules, alias history and one-hop causal context as a supporting signal.
- Review, reject, rename or confirm candidate merges using adjustable thresholds; the Validation mode is intended for manual review.
- Inspect the merged-variable table, filter by anchor and export the table as CSV. Identically labelled variables may be combined automatically under one canonical label; this table includes both these shared labels and confirmed merges.
- Generate interactive sub-diagrams or full-map views, highlighting the anchor and colouring shared variables brown. Full maps can contain disconnected components.
- Retain stakeholder attribution and conflicting link polarities; detect and classify feedback loops around the anchor.
- Export interactive diagrams as high-resolution PNG/JPEG, SVG or standalone HTML.
- Generate static causes-and-consequences figures at the selected depth and export PNG/JPEG (600 dpi), SVG or PDF.

## Technical implementation

The application uses Python, Streamlit (local interface), SQLite, NetworkX, PyVis, pandas, NumPy, SciPy and Matplotlib. No external AI functionality, API credentials, Streamlit Cloud account or university logos are required. Image export uses the browser and Matplotlib; no separate Chromium or Playwright installation is required.

## Installation and local execution

Python 3.11 is recommended. A web browser is required. Internet access is normally needed only to download the source code, Python and dependencies. No GitHub or Streamlit account is needed for a publicly accessible repository. Install dependencies only from trusted sources. Do not expose the local Streamlit port to a network or deploy the software to a public service.

Download the repository from [GitHub](https://github.com/ahmadininm/CLD-Explorer) using **Code → Download ZIP**. Extract the entire archive, including the hidden `.streamlit` folder. The following commands must be run from the extracted repository directory (the directory containing `cld_explorer.py` and `requirements.txt`).

### Windows

1. Install [Python](https://www.python.org/downloads/) and select **Add Python to PATH** during installation. Open the extracted folder in File Explorer, type `cmd` in its address bar and press Enter. Use Command Prompt (not PowerShell) for these commands.
2. Create an isolated Python environment and install dependencies (first use only):

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

3. Start the application:

```bat
.venv\Scripts\python.exe -m streamlit run cld_explorer.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

For subsequent uses, reopen Command Prompt in the same folder and repeat step 3 only.

### macOS

1. Install [Python](https://www.python.org/downloads/) if needed. Open Terminal, type `cd ` (with a trailing space), drag the extracted repository folder into Terminal and press Return.
2. Create an isolated Python environment and install dependencies (first use only):

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

3. Start the application:

```bash
.venv/bin/python -m streamlit run cld_explorer.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

For subsequent uses, return to the same folder in Terminal and repeat step 3 only. The same commands work on Linux with a suitable Python installation.

### Using the application

Open [http://127.0.0.1:8501](http://127.0.0.1:8501) if your browser does not open automatically. Keep the terminal window open while working. To stop the application, press `Ctrl+C` in the terminal. If port 8501 is already in use, stop the other local application or specify an unused port with `--server.port 8502` and visit `http://127.0.0.1:8502`.

The browser is only the local interface: model uploads are sent to the Python process on the same computer, not to a server operated by the research team. The included configuration binds the service to the loopback address and disables Streamlit usage statistics. The application checks these settings before allowing data to be imported.

### Optional Vensim MDL support

XMILE/XML imports work without Node.js. Direct MDL conversion requires [Node.js](https://nodejs.org/) (18 or later; a supported release is recommended) and a compatible, authorised pair of `xmutil.js` and `xmutil.wasm` files. Place both files beside `cld_explorer.py`, or together in `out/Release/`. Restart the application. The sidebar indicates when conversion is available. No converter is downloaded automatically. If the authorised converter files are unavailable, convert the model to XMILE using an appropriate tool before importing it.

Third-party converter redistribution is subject to the applicable licence and notices. Only obtain and use copies you are authorised to use.

## Verification and limitations

The original study included five synthetic verification scenarios and comparison with manual aggregation. The locally distributed version removes the optional external embeddings and conversational feature. It retains the original lexical/contextual fallback, but candidate suggestions may differ from those generated using the embedding-enabled research version. Record the version, threshold, selected maps and confirmed merges for reproducibility. The similarity score is not a calibrated probability of conceptual equivalence. The software supports, rather than replaces, human judgement.

Feedback loops in an aggregated graph may combine causal links from multiple actors; inspect the source CLDs and ownership information before attributing loops to one participant. The full-map view does not guarantee that all selected maps are connected. Very large diagrams may exceed browser canvas or local memory limits. Use the SVG or PDF figure formats when appropriate. The software is intended for qualitative CLD exploration, not numerical system dynamics simulation.

## Data privacy and disclaimer

CLD Explorer is research software designed for local execution. The application does not intentionally transmit model data to its developers or external AI services. The supplied configuration disables usage statistics and uses embedded diagram resources. Third-party libraries and runtimes have not undergone an exhaustive security or network audit. If strict offline processing is required, install dependencies first and then disconnect from the internet or use an approved local firewall policy.

Each session uses an independent temporary SQLite database on the user's computer. Reset database clears the current session only. Source model files are not intentionally modified. Export needed results before resetting or closing the application; data are temporary and sessions may be lost. Temporary directories are normally removed when the session is released or the process exits normally, but crashes, backups, OS caches and browser downloads may leave copies. Reset is not secure erasure and does not remove original model files or previously downloaded exports.

Users are responsible for their computing environment, data permissions, backups, confidentiality and compliance with applicable legal, institutional and research ethics requirements. Confidential or personal data should only be processed in an appropriately authorised and secured local environment. Do not publish research data or sensitive logs in GitHub issues. A modified or separately hosted installation is the responsibility of its operator.

The software is provided on an “as is” and “as available” basis, without warranties of accuracy, security, fitness for a particular purpose or availability. To the extent permitted by applicable law and the applicable software licence, the developers and contributors disclaim liability for losses or damages arising from use of the software. Nothing in this notice excludes liabilities or statutory obligations that cannot lawfully be excluded.

## Versioning and citation

CLD Explorer is actively developed. The application may receive refinements, bug fixes and additional functionality following the version described in the associated manuscript. For reproducible research, please record the software release or commit used in your analysis.

If you use CLD Explorer in academic work, please cite the associated manuscript and the software version used. Full bibliographic details and the DOI can be added following publication.

## Contact

**Software development, code and technical enquiries**

Dr Masoud Ahmadinia | Coventry University, UK  
Email: [ae4045@coventry.ac.uk](mailto:ae4045@coventry.ac.uk)

Dr William (Billy) Schoenberg | isee systems  
Email: [bschoenberg@iseesystems.com](mailto:bschoenberg@iseesystems.com)

**Research, methodology and manuscript enquiries**

Dr Anna Pagani | King's College London, UK  
Email: [anna.pagani@kcl.ac.uk](mailto:anna.pagani@kcl.ac.uk)

Dr William (Billy) Schoenberg | isee systems  
Email: [bschoenberg@iseesystems.com](mailto:bschoenberg@iseesystems.com)

## Licence and data availability

Software reuse and redistribution are subject to the licence authorised by the relevant rights holders. Third-party software remains subject to its own licence and notices. Where a licence has not yet been authorised, availability of the source code does not itself grant permission to redistribute it. The interview-derived CLDs and associated research data are not automatically covered by a software licence. Please contact the research team regarding data access and reuse permissions. Report suspected security vulnerabilities privately to the technical contacts above, without including confidential model content.
