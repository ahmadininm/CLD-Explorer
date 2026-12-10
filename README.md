# CLD Explorer

**Local exploration and selective aggregation of Causal Loop Diagrams (CLDs)**

CLD Explorer is a Python-based research tool for exploring, comparing and selectively aggregating causal loop diagrams. It supports system dynamics and participatory systems mapping by helping researchers identify commonalities, differences and contradictions across stakeholder mental models while retaining the provenance of causal relationships.

**Version:** v1.28 Local  
**Source repository:** [CLD Explorer](https://github.com/ahmadininm/CLD-Explorer)  
**Deployment:** Runs on the user’s own computer, with no hosted application, external AI service or API key required.  
**Licence:** [MIT](LICENSE) (CLD Explorer source code; third-party components are licensed separately).

**Important:** The CLD Explorer research code is made available free of charge for independent local use, subject to the applicable licence. Users download, set up, execute and use the code and its outputs at their own risk, subject to applicable law. Please read the [data privacy and disclaimer](#data-privacy-and-disclaimer) before use and cite the associated research when using the tool in academic work.

## Research background

This research tool was developed in connection with the research manuscript:

> *Embracing complexity in estate regeneration: making mental models explicit with a novel CLD explorer.* Submitted to *System Dynamics Review* (2026).

The study investigates stakeholder perceptions of social housing estate regeneration in England. It draws on 38 interviews conducted in 2023, with a detailed analysis of 15 CLDs representing housing associations, residents and architects.

Rather than consolidating all perspectives into a single comprehensive model, the approach enables selective aggregation around a shared anchor variable, supporting the exploration of convergent and divergent perspectives while retaining stakeholder-specific causal links and polarities.

Although developed in the context of social housing, the tool is intended to support CLD analysis across other research domains.

## Main features

- Import XMILE (`.xmile`, `.xml`) files and, with the optional authorised converter, Vensim (`.mdl`) files.
- Extract and store variables, causal links, polarities and stakeholder metadata in a temporary, session-specific local SQLite database.
- Inspect causal links and edit existing link polarities, types and notes, perform local structural checks and export Mermaid graph code.
- Identify potential variable merges using deterministic, rule-based natural language processing (NLP), combining lexical similarity, synonym rules, alias history and one-hop causal context as a supporting signal.
- Review, reject, rename or confirm candidate merges using adjustable thresholds; the Validation mode is intended for manual review.
- Inspect the merged-variable table, filter by anchor and export the table as CSV. Identically labelled variables may be combined automatically under one canonical label; this table includes both these shared labels and confirmed merges.
- Generate interactive sub-diagrams or full-map views, highlighting the anchor and colouring shared variables brown. Full maps can contain disconnected components.
- Retain stakeholder attribution and conflicting link polarities; detect and classify feedback loops around the anchor.
- Export interactive diagrams as high-resolution PNG/JPEG, SVG or standalone HTML.
- Generate static causes-and-consequences figures at the selected depth and export PNG/JPEG (600 dpi), SVG or PDF.

## Technical implementation

The application uses Python, Streamlit (local interface), SQLite, NetworkX, PyVis, pandas, NumPy, SciPy and Matplotlib. Candidate matching uses deterministic, rule-based NLP: label normalisation, token overlap, fuzzy string comparison, predefined synonym rules and retained alias history. One-hop causal context can strengthen an existing lexical match but cannot trigger a match on its own. The local version does not use machine learning models, embeddings, generative AI or large language models (LLMs) during execution. No external AI services, API credentials or Streamlit Cloud account are required. Image export uses the browser and Matplotlib; no separate Chromium or Playwright installation is required.

## Installation and local execution

**Python 3.11 is recommended** and has been used successfully to launch the tool. Newer Python versions may not be compatible with all dependencies; installation problems have been reported with Python 3.14. If multiple Python versions are installed, explicitly select Python 3.11 when creating the virtual environment. A web browser is required. Internet access is normally needed only to download the source code, Python and dependencies. No GitHub or Streamlit account is needed for a publicly accessible repository. Install dependencies only from trusted sources. Do not expose the local Streamlit port to a network or deploy the tool to a public service.

Download the repository from [GitHub](https://github.com/ahmadininm/CLD-Explorer) using **Code → Download ZIP**. Extract the entire archive, including the hidden `.streamlit` folder. The following commands must be run from the extracted repository directory (the directory containing `cld_explorer.py` and `requirements.txt`).

### Windows

1. Install [Python 3.11](https://www.python.org/downloads/) and select **Add Python to PATH** during installation, keeping the Windows Python launcher enabled if offered. Open the extracted folder in File Explorer, type `cmd` in its address bar and press Enter. Use Command Prompt (not PowerShell) for these commands.
2. Create an isolated Python environment and install dependencies (first use only):

```bat
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If the `py` launcher is unavailable, run `python --version` to confirm that Python 3.11 is selected, then use `python -m venv .venv` instead of the first command. If an existing `.venv` was created using an incompatible Python version, remove that virtual environment (not your model files) and recreate it with Python 3.11.

3. Start the application:

```bat
.venv\Scripts\python.exe -m streamlit run cld_explorer.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

For subsequent uses, reopen Command Prompt in the same folder and repeat step 3 only.

### macOS

1. Install [Python 3.11](https://www.python.org/downloads/) if needed. Open Terminal, type `cd ` (with a trailing space), drag the extracted repository folder into Terminal and press Return.
2. Create an isolated Python environment and install dependencies (first use only):

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

If `python3.11` is not recognised, check that Python 3.11 is installed and available in Terminal. Use `python3 -m venv .venv` only if `python3 --version` reports Python 3.11. If necessary, recreate an existing virtual environment that was created with an incompatible Python version.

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

The converter files `xmutil.js` and `xmutil.wasm` are builds derived from [XMUtil](https://github.com/bobeberlein/xmutil), whose upstream project is distributed under the MIT licence. Credit belongs to the original XMUtil copyright holders and contributors. The converter remains subject to the [original XMUtil licence](https://github.com/bobeberlein/xmutil/blob/master/LICENSE.md) and any applicable third-party notices. Copies of the converter must retain the applicable copyright and licence notices, including the original licence text when redistributed. Only obtain and use copies you are authorised to use.

## Verification and limitations

The original study included five synthetic verification scenarios and comparison with manual aggregation. The locally distributed version removes the optional external embeddings and conversational feature. It retains the original lexical/contextual fallback, but candidate suggestions may differ from those generated using the embedding-enabled research version. Equivalence of candidate suggestions and analytical results across versions should not be assumed. Record the version, threshold, selected maps and confirmed merges for reproducibility. The similarity score is not a calibrated probability of conceptual equivalence. The tool supports, rather than replaces, human judgement.

Feedback loops in an aggregated graph may combine causal links from multiple actors; inspect the source CLDs and ownership information before attributing loops to one participant. The full-map view does not guarantee that all selected maps are connected. Very large diagrams and exhaustive feedback-loop enumeration may exceed browser canvas, processing-time or local memory limits. CSV exports may contain user-supplied labels and other model text. Open CSV files as text or import columns as text, and do not enable untrusted formulas. Use the SVG or PDF figure formats when appropriate. The tool is intended for qualitative CLD exploration, not numerical system dynamics simulation.

## Data privacy and disclaimer

CLD Explorer is experimental research code designed for independent local execution. The authors and contributors do not operate a hosted service for this release and have no access to users’ locally processed model data through its intended local operation. The code does not intentionally transmit model data to the research team or external AI services. The supplied configuration disables usage statistics and uses embedded diagram resources. Third-party libraries and runtimes have not undergone an exhaustive security or network audit. If strict offline processing is required, install dependencies first and then disconnect from the internet or use an approved local firewall policy.

Each session uses an independent temporary SQLite database on the user's computer. Reset database clears the current session only. Source model files are not intentionally modified. Export needed results before resetting or closing the application; data are temporary and sessions may be lost. Temporary directories are normally removed when the session is released or the process exits normally, but crashes, backups, OS caches and browser downloads may leave copies. Reset is not secure erasure and does not remove original model files or previously downloaded exports.

### Independent use and user responsibilities

The code is intended for academic, educational and exploratory use. It is not a managed service, secure data repository, certified decision-support system or substitute for professional judgement. Users operate their own local installations independently. Downloading the code from GitHub does not transmit model files to the research team. GitHub and other services used to obtain the code or its dependencies are subject to their own terms and privacy policies.

**Users assume responsibility for their own use of the code and its outputs, subject to applicable law.** This includes:

- Determining whether the code is suitable for their intended purpose and independently verifying imported models, suggested merges, causal relationships, figures and analytical results before relying on them.
- Maintaining independent backups of original data, intermediate work and exported results, and taking appropriate precautions against data loss or corruption.
- Setting up, operating, securing and maintaining their own computing environment, including dependencies, local server, temporary files and exports.
- Ensuring that they have permission to process the data they use and complying with applicable data protection, confidentiality, intellectual property, contractual, institutional and research ethics requirements.
- Managing any modifications, integrations, redistribution or independent deployments they undertake, subject to the relevant licences and applicable law.

Run the code locally as instructed. Do not expose the local service to other devices or the internet through a tunnel, proxy, port forwarding or otherwise. Anyone who independently modifies, hosts or provides access to the tool is responsible for their own operation and associated data processing. The research team does not administer users' installations or manage their data. Do not share confidential model content, personal data, credentials or sensitive logs in public issues or technical enquiries.

### No warranty and limitation of liability

To the maximum extent permitted by applicable law, the research code and accompanying materials are provided **“AS IS” and “AS AVAILABLE”**, without warranties of any kind, whether express or implied, including warranties of accuracy, completeness, reliability, security, confidentiality, availability, merchantability, fitness for a particular purpose or non-infringement. No assurance is given that the code or its outputs are free from errors, defects or vulnerabilities. The authors, contributors and relevant rights holders make no commitment to provide technical support, maintenance, updates, security patches or continued availability.

To the maximum extent permitted by applicable law, the authors, contributors and relevant rights holders shall not be liable for any claims, losses, damages, costs or expenses arising out of or in connection with downloading, setting up, executing, using, modifying, misusing, being unable to use or relying on the code, its dependencies or its outputs. This includes direct, indirect, incidental, special and consequential losses, loss or corruption of data, unauthorised disclosure, security incidents, interruption, and errors in research or decisions based on the outputs.

Nothing in this notice excludes or restricts any liability, statutory right or obligation that cannot lawfully be excluded or restricted under applicable law. The applicable licence governs permissions to use, copy, modify and redistribute the code; this notice does not override that licence or mandatory law.


## Versioning and citation

The distributed version may differ from the version described in the associated manuscript. Updates and continued maintenance are not guaranteed. For reproducible research, please record the code release or commit used in your analysis.

If you use CLD Explorer in research, academic publications, reports or derived research outputs, please cite the associated research paper and identify the version of the code or GitHub commit used. The manuscript is identified in the Research background section above. Full bibliographic details and the DOI can be added following publication, when available. This citation request reflects academic good practice and is not an additional condition of the MIT licence.

## Contact
Dr Anna Pagani | King's College London, UK  
Email: [anna.pagani@kcl.ac.uk](mailto:anna.pagani@kcl.ac.uk)

Dr Masoud Ahmadinia | Coventry University, UK  
Email: [ae4045@coventry.ac.uk](mailto:ae4045@coventry.ac.uk)

Dr William (Billy) Schoenberg | isee systems  
Email: [bschoenberg@iseesystems.com](mailto:bschoenberg@iseesystems.com)

Ms Jaime Bainbridge | University College London, UK   
Email: [jaime.bainbridge@ucl.ac.uk](mailto:jaime.bainbridge@ucl.ac.uk)

## Licence and data availability

The CLD Explorer source code is made available under the [MIT licence](LICENSE). No fee or subscription is charged by the research team for use of the code. Users are requested to cite the associated manuscript and identify the version used in academic publications and other research outputs, as described above.

The MIT licence permits use, copying, modification and redistribution, including commercial use, subject to its terms, including retention of the copyright and permission notices. It provides no warranty and does not create an obligation to provide maintenance or support. Third-party components remain subject to their own licences and required notices. In particular, the optional XMUtil converter (`xmutil.js` and `xmutil.wasm`) is separately licensed under its original MIT licence; see [LICENSE-XMUTIL.md](LICENSE-XMUTIL.md) and the [upstream repository](https://github.com/bobeberlein/xmutil). Retain all applicable third-party copyright and licence notices.

The interview-derived CLDs and associated research data are not covered by permission to use the code. The original interview research was approved by the Bartlett School of Environment Energy and Resources Local Research Ethics Committee (BSEER LREC), University College London, on 16 March 2023. The associated project was registered under UCL data protection reference Z6364106/2023/03/59. The CLDs used in this study were anonymised. This original ethics approval does not constitute approval for independent users’ own research or data processing. Please contact the research team regarding data access and reuse permissions. Report suspected security vulnerabilities privately to the technical contacts (Masoud Ahmadinia or William Schoenberg) above, without including confidential model content. The contact details are provided for enquiries only and do not imply a commitment to provide ongoing support or maintenance.
