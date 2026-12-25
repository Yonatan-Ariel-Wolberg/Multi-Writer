"""
Multi-Writer — BlueprintShelf: 50-Template Cross-Editor Library & Snippet Galleries
==============================================================================
Module:       multi_writer.core.template_library
Layer:        Core — BlueprintShelf / Tabularium / ChromaPlot
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (dataclasses, typing)

Purpose:
    Single source of truth for BlueprintShelf's 50 original MIT-licensed document
    templates across 5 writing domains plus publication-grade Tabularium
    table and ChromaPlot figure galleries. Every template yields synchronized
    VellumMark Markdown, compilable TeXAtelier LaTeX, and a BookSpine
    project hierarchy.

Security & Rootless Invariants:
    - 100% offline, pure-stdlib static catalog with zero network fetches,
      zero dynamic code evaluation, and zero third-party copyrighted payloads.

Key Exports:
    - `DocumentTemplate`, `TemplateLibrary`, `TableTemplateGallery`,
      `FigureTemplateGallery`
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class DocumentTemplate:
    """Represents a cross-editor document template with Markdown, LaTeX, and Binder scaffold."""

    id: str
    name: str
    category: str
    subcategory: str
    description: str
    tags: List[str]
    markdown: str
    latex: str
    binder_structure: List[Dict[str, Any]]
    word_style_profile: str = "standard"


def _doc_node(title: str, content: str) -> Dict[str, Any]:
    """Create a normalized Scrivener binder text document node."""
    return {
        "title": title,
        "type": "text",
        "content": content,
    }


def _folder_node(
    title: str,
    children: Optional[List[Dict[str, Any]]] = None,
    content: str = "",
) -> Dict[str, Any]:
    """Create a normalized Scrivener binder folder node."""
    return {
        "title": title,
        "type": "folder",
        "content": content,
        "children": list(children) if children else [],
    }


# ==============================================================================
# 1. Cross-Editor Document Templates (50 Original MIT Templates Across 5 Domains)
# ==============================================================================

_CAT_ACADEMIC = "Journals & Academic"
_CAT_TECHNICAL = "Technical Writing & Manuals"
_CAT_FICTION = "Fiction & Screenwriting"
_CAT_NONFICTION = "Non-Fiction & Books"
_CAT_PROFESSIONAL = "Professional & Correspondence"


def _build_document_templates() -> List[DocumentTemplate]:
    """Build and return the complete BlueprintShelf catalog of 50 original MIT document templates."""
    templates: List[DocumentTemplate] = [
        # ------------------------------------------------------------------
        # Category 1: Journals & Academic (18 templates)
        # ------------------------------------------------------------------
        DocumentTemplate(
            id="academic_article",
            name="Standard Academic Article",
            category=_CAT_ACADEMIC,
            subcategory="General Journal",
            description="Single-column scholarly research manuscript with abstract, equations, booktabs results table, and references.",
            tags=["journal", "article", "academic", "research", "imrad", "latex", "markdown"],
            word_style_profile="academic",
            markdown=(
                "# Empirical Analysis of Distributed Coordination Protocols\n\n"
                "**Authors:** Elena Vasquez^1^, Marcus Chen^2^  \n"
                "**Affiliations:** ^1^Department of Computer Science, Northbridge University; ^2^Systems Research Institute  \n"
                "**Correspondence:** e.vasquez@example.edu\n\n"
                "## Abstract\n\n"
                "Distributed coordination protocols underpin modern fault-tolerant data infrastructure, yet their tail latency varies sharply under asymmetric network load. "
                "We formulate a discrete-time state-transition model and benchmark an adaptive quorum protocol against a static baseline across 16 to 64 nodes. "
                "Our optimized scheduler lowers median commit latency by 69.3% while sustaining linear throughput scaling [@lamport1998; @ongaro2014].\n\n"
                "**Keywords:** distributed systems, consensus, tail latency, empirical benchmarking\n\n"
                "## 1. Introduction\n\n"
                "Replicated state machines require strong consistency guarantees without sacrificing availability during transient packet loss [@lamport1998]. "
                "We model cluster state progression $S_t$ under control input $U_t$ and stochastic network jitter $W_t$:\n\n"
                "$$\nS_{t+1} = \\Phi(S_t, U_t) + W_t\n$$\n\n"
                "## 2. Methodology\n\n"
                "We evaluated two protocol configurations on an isolated cluster with deterministic fault injection. "
                "Each workload was repeated across five randomized seeds to quantify inter-run variance.\n\n"
                "## 3. Results\n\n"
                "| Configuration | Median Latency (ms) | P99 Latency (ms) | Throughput (req/s) |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Baseline Quorum | 124.5 | 318.2 | 4,500 |\n"
                "| Adaptive Quorum | 38.2 | 91.4 | 18,200 |\n\n"
                "## 4. Discussion and Conclusion\n\n"
                "Adaptive batching eliminates leader serialization bottlenecks while maintaining strict linearizability. "
                "Future work will extend the protocol to geo-distributed deployments.\n\n"
                "## References\n\n"
                "- [@lamport1998] Lamport, L. (1998). The Part-Time Parliament.\n"
                "- [@ongaro2014] Ongaro, D., & Ousterhout, J. (2014). In Search of an Understandable Consensus Algorithm.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{amsmath,amsfonts,amssymb}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{microtype}\n\n"
                "\\title{Empirical Analysis of Distributed Coordination Protocols}\n"
                "\\author{Elena Vasquez\\thanks{Department of Computer Science, Northbridge University. Email: e.vasquez@example.edu} \\and Marcus Chen\\thanks{Systems Research Institute}}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "Distributed coordination protocols underpin modern fault-tolerant data infrastructure, yet their tail latency varies sharply under asymmetric network load. "
                "We formulate a discrete-time state-transition model and benchmark an adaptive quorum protocol against a static baseline, reducing median commit latency by 69.3\\%.\n"
                "\\end{abstract}\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:intro}\n"
                "Replicated state machines require strong consistency guarantees during transient packet loss \\cite{lamport1998}. "
                "Cluster state evolution is captured in Equation~\\eqref{eq:state}:\n\n"
                "\\begin{equation}\n"
                "S_{t+1} = \\Phi(S_t, U_t) + W_t\n"
                "\\label{eq:state}\n"
                "\\end{equation}\n\n"
                "\\section{Methodology}\n"
                "\\label{sec:method}\n"
                "We evaluated baseline and adaptive configurations on an isolated cluster with deterministic fault injection across five randomized seeds.\n\n"
                "\\section{Results}\n"
                "\\label{sec:results}\n"
                "Table~\\ref{tab:results} summarizes median latency, P99 latency, and sustained throughput.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Performance Metrics Across Protocol Configurations}\n"
                "  \\label{tab:results}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Configuration & Median Latency (ms) & P99 Latency (ms) & Throughput (req/s) \\\\\n"
                "    \\midrule\n"
                "    Baseline Quorum & 124.5 & 318.2 & 4,500 \\\\\n"
                "    Adaptive Quorum & 38.2 & 91.4 & 18,200 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Discussion and Conclusion}\n"
                "\\label{sec:conclusion}\n"
                "Adaptive batching eliminates leader serialization bottlenecks while maintaining strict linearizability.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract & Keywords", "# Abstract\n\nSummarize problem, method, key quantitative outcome, and significance.\n"),
                    _doc_node("1. Introduction", "# 1. Introduction\n\nFrame the research gap, motivation, and formal objectives.\n"),
                    _doc_node("2. Methodology", "# 2. Methodology\n\nSpecify experimental design, mathematical formulation, and reproducibility parameters.\n"),
                    _doc_node("3. Results", "# 3. Results\n\nReport primary findings with exact metrics and benchmark tables.\n"),
                    _doc_node("4. Discussion & Conclusion", "# 4. Discussion and Conclusion\n\nInterpret mechanisms, limitations, and future directions.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Literature Notes", "# Literature Notes\n\nKey references and comparative benchmarks.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="ieee_transactions",
            name="IEEE Transactions / Conference",
            category=_CAT_ACADEMIC,
            subcategory="Engineering & CS",
            description="Two-column IEEEtran conference/transactions paper with IEEEkeywords, system model equation, and scaling table.",
            tags=["ieee", "ieeetran", "engineering", "computer science", "two-column", "conference"],
            word_style_profile="ieee",
            markdown=(
                "# Scalable Scheduling Architecture for Heterogeneous Compute Clusters\n\n"
                "**Authors:** Elena Vasquez (Northbridge University), Marcus Chen (Systems Research Institute)  \n"
                "**Index Terms:** Parallel computing, distributed scheduling, heterogeneous clusters, scalability\n\n"
                "## Abstract\n\n"
                "Heterogeneous accelerators complicate workload placement across high-throughput compute clusters. "
                "We present a contention-aware scheduling architecture that balances memory bandwidth and synchronization overhead, achieving 89.4% parallel efficiency at 32 nodes.\n\n"
                "## I. Introduction\n\n"
                "Modern compute fabrics combine multi-core processors with specialized accelerators [@dean2008]. "
                "Static task partitioning leaves memory channels underutilized under skewed job durations.\n\n"
                "## II. System Model\n\n"
                "Aggregate cluster throughput $T$ across $N$ heterogeneous workers with capacity $C_i$ and service time $\\tau_i$ is:\n\n"
                "$$\nT = \\sum_{i=1}^{N} \\frac{C_i}{\\tau_i}\n$$\n\n"
                "## III. Experimental Evaluation\n\n"
                "| Cluster Nodes | Speedup ($\\times$) | Parallel Efficiency (%) | Energy/Job (kJ) |\n"
                "| :---: | :---: | :---: | :---: |\n"
                "| 8 | 7.6 | 95.0 | 1.82 |\n"
                "| 16 | 14.8 | 92.5 | 1.91 |\n"
                "| 32 | 28.6 | 89.4 | 2.04 |\n\n"
                "## IV. Conclusion\n\n"
                "Contention-aware placement sustains near-linear scaling without modifying application kernels.\n"
            ),
            latex=(
                "\\documentclass[conference]{IEEEtran}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage{amsmath,amsfonts,amssymb}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{cite}\n"
                "\\usepackage{booktabs}\n\n"
                "\\title{Scalable Scheduling Architecture for Heterogeneous Compute Clusters}\n"
                "\\author{\\IEEEauthorblockN{Elena Vasquez and Marcus Chen}\n"
                "\\IEEEauthorblockA{Department of Computer Science, Northbridge University\\\\\n"
                "Email: e.vasquez@example.edu}}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "Heterogeneous accelerators complicate workload placement across high-throughput compute clusters. "
                "We present a contention-aware scheduling architecture achieving 89.4\\% parallel efficiency at 32 nodes.\n"
                "\\end{abstract}\n\n"
                "\\begin{IEEEkeywords}\n"
                "Parallel computing, distributed scheduling, heterogeneous clusters, scalability.\n"
                "\\end{IEEEkeywords}\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:intro}\n"
                "Modern compute fabrics combine multi-core processors with specialized accelerators \\cite{dean2008}.\n\n"
                "\\section{System Model}\n"
                "\\label{sec:model}\n"
                "Aggregate cluster throughput $T$ is formalized in Equation~\\eqref{eq:throughput}:\n"
                "\\begin{equation}\n"
                "T = \\sum_{i=1}^{N} \\frac{C_i}{\\tau_i}\n"
                "\\label{eq:throughput}\n"
                "\\end{equation}\n\n"
                "\\section{Experimental Evaluation}\n"
                "\\label{sec:eval}\n"
                "Table~\\ref{tab:ieee_eval} reports strong-scaling metrics.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Strong-Scaling Cluster Performance}\n"
                "  \\label{tab:ieee_eval}\n"
                "  \\begin{tabular}{c c c c}\n"
                "    \\toprule\n"
                "    Nodes & Speedup & Efficiency (\\%) & Energy/Job (kJ) \\\\\n"
                "    \\midrule\n"
                "    8 & 7.6 & 95.0 & 1.82 \\\\\n"
                "    16 & 14.8 & 92.5 & 1.91 \\\\\n"
                "    32 & 28.6 & 89.4 & 2.04 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Conclusion}\n"
                "\\label{sec:conclusion}\n"
                "Contention-aware placement sustains near-linear scaling without modifying application kernels.\n\n"
                "\\bibliographystyle{IEEEtran}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract & Index Terms", "# Abstract\n\nConcise IEEE summary and IEEEkeywords.\n"),
                    _doc_node("I. Introduction", "# I. Introduction\n\nProblem motivation and contributions.\n"),
                    _doc_node("II. System Model", "# II. System Model\n\nFormal equations and architecture diagram.\n"),
                    _doc_node("III. Evaluation", "# III. Experimental Evaluation\n\nBenchmark tables and ablation analysis.\n"),
                    _doc_node("IV. Conclusion", "# IV. Conclusion\n\nSummary and future work.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Benchmark Logs", "# Benchmark Logs\n\nCluster hardware specifications and raw timings.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="acm_conference",
            name="ACM Conference Proceedings (SIGCONF)",
            category=_CAT_ACADEMIC,
            subcategory="Computer Science",
            description="ACM SIGCONF two-column proceedings template using acmart with CCS concepts, keywords, and evaluation table.",
            tags=["acm", "acmart", "sigconf", "computer science", "proceedings"],
            word_style_profile="academic",
            markdown=(
                "# Low-Footprint Stream Processing on Resource-Constrained Edge Nodes\n\n"
                "**Author:** Amara Okafor (Institute of Computing Research)  \n"
                "**Keywords:** stream processing, edge computing, bounded latency, memory management\n\n"
                "## Abstract\n\n"
                "Continuous analytics on edge hardware must satisfy strict memory budgets and deterministic latency bounds. "
                "We introduce a zero-copy ring-buffer operator graph that trims 99th-percentile latency from 24.7 ms to 8.9 ms under sustained burst load.\n\n"
                "## 1. Introduction\n\n"
                "Edge deployments process high-frequency telemetry locally to preserve bandwidth and user privacy [@zaharia2016].\n\n"
                "## 2. Operator Graph Architecture\n\n"
                "We minimize expected estimation error $\\mathcal{L}(\\theta)$ over sliding windows:\n\n"
                "$$\n\\mathcal{L}(\\theta) = \\mathbb{E}_{x \\sim \\mathcal{D}} \\left[ \\| f_\\theta(x) - y \\|_2^2 \\right]\n$$\n\n"
                "## 3. Experimental Evaluation\n\n"
                "| Target Device | Peak RAM (MB) | P50 Latency (ms) | P99 Latency (ms) |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Edge Node A | 42.1 | 4.8 | 12.4 |\n"
                "| Edge Node B | 28.6 | 3.1 | 8.9 |\n\n"
                "## 4. Conclusion\n\n"
                "Zero-copy scheduling enables predictable real-time inference within tight edge memory envelopes.\n"
            ),
            latex=(
                "\\documentclass[sigconf]{acmart}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{amsmath,amssymb}\n\n"
                "\\title{Low-Footprint Stream Processing on Resource-Constrained Edge Nodes}\n"
                "\\author{Amara Okafor}\n"
                "\\affiliation{%\n"
                "  \\institution{Institute of Computing Research}\n"
                "  \\city{Johannesburg}\n"
                "  \\country{South Africa}\n"
                "}\n"
                "\\email{a.okafor@example.org}\n\n"
                "\\begin{document}\n\n"
                "\\begin{abstract}\n"
                "Continuous analytics on edge hardware must satisfy strict memory budgets and deterministic latency bounds. "
                "We introduce a zero-copy ring-buffer operator graph that lowers P99 latency to 8.9 ms under burst load.\n"
                "\\end{abstract}\n\n"
                "\\keywords{stream processing, edge computing, bounded latency, memory management}\n"
                "\\maketitle\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:intro}\n"
                "Edge deployments process high-frequency telemetry locally to preserve bandwidth and user privacy \\cite{zaharia2016}.\n\n"
                "\\section{Operator Graph Architecture}\n"
                "\\label{sec:arch}\n"
                "Our sliding-window estimator optimizes the objective in Equation~\\eqref{eq:loss}:\n"
                "\\begin{equation}\n"
                "\\mathcal{L}(\\theta) = \\mathbb{E}_{x \\sim \\mathcal{D}} \\left[ \\| f_\\theta(x) - y \\|_2^2 \\right]\n"
                "\\label{eq:loss}\n"
                "\\end{equation}\n\n"
                "\\section{Experimental Evaluation}\n"
                "\\label{sec:results}\n"
                "Latency and memory results are reported in Table~\\ref{tab:acm}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Edge Device Latency and Memory Footprint}\n"
                "  \\label{tab:acm}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Target Device & Peak RAM (MB) & P50 (ms) & P99 (ms) \\\\\n"
                "    \\midrule\n"
                "    Edge Node A & 42.1 & 4.8 & 12.4 \\\\\n"
                "    Edge Node B & 28.6 & 3.1 & 8.9 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Conclusion}\n"
                "Zero-copy scheduling enables predictable real-time inference on constrained edge nodes.\n\n"
                "\\bibliographystyle{ACM-Reference-Format}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract & CCS Concepts", "# Abstract\n\nSummary and ACM CCS taxonomy terms.\n"),
                    _doc_node("1. Introduction", "# 1. Introduction\n\nContext, motivation, and paper roadmap.\n"),
                    _doc_node("2. Architecture", "# 2. Operator Graph Architecture\n\nSystem design and invariants.\n"),
                    _doc_node("3. Evaluation", "# 3. Experimental Evaluation\n\nDatasets, baselines, and latency tables.\n"),
                    _doc_node("4. Conclusion", "# 4. Conclusion\n\nTakeaways and artifact availability.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Artifact Checklist", "# Artifact Evaluation Notes\n\nContainer image digest and reproduction script.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="nature_springer",
            name="Nature / Springer Scientific Article",
            category=_CAT_ACADEMIC,
            subcategory="Multidisciplinary Sciences",
            description="Springer Nature sn-jnl scientific manuscript with structured abstract, Results-before-Methods layout, and data availability.",
            tags=["nature", "springer", "sn-jnl", "life sciences", "physics", "multidisciplinary"],
            word_style_profile="academic",
            markdown=(
                "# Direct Observation of Sustained Coherence in Coupled Nanoscale Lattices\n\n"
                "**Authors:** Clara Lindqvist^1^\\*, David Mensah^1^  \n"
                "**Affiliation:** ^1^Institute for Condensed Matter Physics  \n"
                "**Keywords:** quantum coherence, nanoscale lattices, spectroscopy, open quantum systems\n\n"
                "## Abstract\n\n"
                "Maintaining phase coherence in solid-state lattices at elevated operating temperatures remains a central obstacle for scalable photonic sensors. "
                "Here we report spectroscopic evidence of protected collective modes exhibiting a 3.4-fold extension in dephasing time across patterned waveguide arrays.\n\n"
                "## Introduction\n\n"
                "Coupled cavity arrays provide a tunable testbed for exploring non-equilibrium many-body dynamics [@nielsen2010].\n\n"
                "## Results\n\n"
                "The effective coupled-mode Hamiltonian governing cavity frequency $\\omega$ and drive strength $\\Omega$ is:\n\n"
                "$$\n\\hat{H} = \\hbar \\omega \\hat{a}^\\dagger \\hat{a} + \\frac{1}{2} \\hbar \\Omega \\hat{\\sigma}_z\n$$\n\n"
                "| Lattice Geometry | Dephasing Time $T_2$ ($\\mu$s) | Quality Factor $Q$ | Temperature (K) |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Unpatterned Control | 14.2 | $1.1 \\times 10^5$ | 77 |\n"
                "| Protected Array | 48.6 | $3.8 \\times 10^5$ | 77 |\n\n"
                "## Discussion\n\n"
                "Topological band shielding suppresses local scattering channels without requiring cryogenic dilution refrigeration.\n\n"
                "## Methods\n\n"
                "Samples were fabricated via electron-beam lithography and probed using time-resolved interferometry.\n\n"
                "## Data Availability\n\n"
                "Raw interferograms and analysis scripts are deposited in an open institutional repository.\n"
            ),
            latex=(
                "\\documentclass[sn-standardnature]{sn-jnl}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{amsmath,amssymb,amsfonts}\n"
                "\\usepackage{booktabs}\n\n"
                "\\begin{document}\n\n"
                "\\title[Sustained Nanoscale Coherence]{Direct Observation of Sustained Coherence in Coupled Nanoscale Lattices}\n"
                "\\author*[1]{\\fnm{Clara} \\sur{Lindqvist}}\\email{c.lindqvist@example.org}\n"
                "\\author[1]{\\fnm{David} \\sur{Mensah}}\n"
                "\\affil[1]{\\orgname{Institute for Condensed Matter Physics}, \\orgaddress{\\country{United Kingdom}}}\n\n"
                "\\abstract{Maintaining phase coherence in solid-state lattices at elevated temperatures remains a central obstacle for photonic sensors. "
                "Here we report spectroscopic evidence of protected collective modes exhibiting a 3.4-fold extension in dephasing time.}\n\n"
                "\\keywords{Quantum coherence, Nanoscale lattices, Spectroscopy}\n\n"
                "\\maketitle\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:nature_intro}\n"
                "Coupled cavity arrays provide a tunable testbed for exploring non-equilibrium dynamics \\cite{nielsen2010}.\n\n"
                "\\section{Results}\n"
                "\\label{sec:nature_results}\n"
                "The effective coupled-mode Hamiltonian is given by Equation~\\eqref{eq:hamiltonian}:\n"
                "\\begin{equation}\n"
                "\\hat{H} = \\hbar \\omega \\hat{a}^\\dagger \\hat{a} + \\frac{1}{2} \\hbar \\Omega \\hat{\\sigma}_z\n"
                "\\label{eq:hamiltonian}\n"
                "\\end{equation}\n\n"
                "\\section{Discussion}\n"
                "\\label{sec:nature_disc}\n"
                "Topological band shielding suppresses local scattering channels at liquid-nitrogen temperatures.\n\n"
                "\\section{Methods}\n"
                "\\label{sec:nature_methods}\n"
                "Samples were fabricated via electron-beam lithography and characterized via time-resolved interferometry.\n\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract", "# Abstract\n\nUnreferenced summary paragraph (150-200 words).\n"),
                    _doc_node("Introduction", "# Introduction\n\nBroad scientific context and key discovery.\n"),
                    _doc_node("Results", "# Results\n\nExperimental observations, equations, and primary figures.\n"),
                    _doc_node("Discussion", "# Discussion\n\nMechanistic interpretation and broader significance.\n"),
                    _doc_node("Methods & Data Availability", "# Methods\n\nProtocols, statistics, and open data declarations.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Extended Data Notes", "# Extended Data Notes\n\nSupplementary tables and measurement calibrations.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="springer_lncs",
            name="Springer LNCS (Lecture Notes in Computer Science)",
            category=_CAT_ACADEMIC,
            subcategory="CS Proceedings",
            description="Official Springer llncs proceedings format with running headers, keywords inside abstract, and splncs04 bibliography.",
            tags=["springer", "lncs", "llncs", "computer science", "proceedings", "conference"],
            word_style_profile="academic",
            markdown=(
                "# Calibrated Message Passing for Relational Knowledge Graphs\n\n"
                "**Authors:** Hannah Weber^1^, Priya Nair^2^  \n"
                "**Affiliations:** ^1^Department of Informatics, Central Technical University; ^2^Alpine Research Labs  \n"
                "**Keywords:** Representation Learning, Knowledge Graphs, Uncertainty Calibration\n\n"
                "## Abstract\n\n"
                "Graph neural networks excel at link prediction over multi-relational knowledge graphs but frequently output overconfident probabilities on unseen relation triples. "
                "We introduce a temperature-scaled neighborhood aggregation layer that reduces expected calibration error by 41% without degrading hits-at-10 accuracy.\n\n"
                "## 1. Introduction\n\n"
                "Structured knowledge bases support scientific discovery and clinical decision support, where well-calibrated confidence estimates are indispensable.\n\n"
                "## 2. Methodology\n\n"
                "Let $\\mathcal{G} = (\\mathcal{V}, \\mathcal{E})$ denote a directed relational graph. Node representations update at layer $k+1$ via:\n\n"
                "$$\n\\mathbf{h}_v^{(k+1)} = \\sigma \\left( \\sum_{u \\in \\mathcal{N}(v)} \\mathbf{W} \\mathbf{h}_u^{(k)} \\right)\n$$\n\n"
                "## 3. Experimental Results\n\n"
                "| Model Variant | MRR | Hits@10 | ECE (%) |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Baseline GNN | 0.412 | 0.684 | 9.8 |\n"
                "| Calibrated MPNN | 0.427 | 0.701 | 5.8 |\n\n"
                "## 4. Conclusion\n\n"
                "Post-hoc and architectural calibration jointly improve reliability in relational reasoning.\n"
            ),
            latex=(
                "\\documentclass[runningheads]{llncs}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n\n"
                "\\begin{document}\n\n"
                "\\title{Calibrated Message Passing for Relational Knowledge Graphs}\n"
                "\\titlerunning{Calibrated Message Passing}\n\n"
                "\\author{Hannah Weber\\inst{1} \\and Priya Nair\\inst{2}}\n"
                "\\authorrunning{H. Weber and P. Nair}\n"
                "\\institute{Central Technical University, Berlin, Germany \\and Alpine Research Labs, Zurich, Switzerland}\n\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "Graph neural networks excel at link prediction but frequently output overconfident probabilities on unseen triples. "
                "We introduce a temperature-scaled neighborhood aggregation layer that reduces expected calibration error by 41\\%.\n"
                "\\keywords{Representation Learning \\and Knowledge Graphs \\and Calibration.}\n"
                "\\end{abstract}\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:lncs_intro}\n"
                "Structured knowledge bases support scientific discovery where calibrated confidence estimates are essential.\n\n"
                "\\section{Methodology}\n"
                "\\label{sec:lncs_method}\n"
                "Let $\\mathcal{G} = (\\mathcal{V}, \\mathcal{E})$ denote a relational graph. Node states evolve according to Equation~\\eqref{eq:gnn}:\n"
                "\\begin{equation}\n"
                "\\mathbf{h}_v^{(k+1)} = \\sigma \\left( \\sum_{u \\in \\mathcal{N}(v)} \\mathbf{W} \\mathbf{h}_u^{(k)} \\right)\n"
                "\\label{eq:gnn}\n"
                "\\end{equation}\n\n"
                "\\section{Experimental Results}\n"
                "\\label{sec:lncs_results}\n"
                "Empirical calibration gains are summarized in Table~\\ref{tab:lncs}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Link Prediction and Calibration Performance}\n"
                "  \\label{tab:lncs}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Model Variant & MRR & Hits@10 & ECE (\\%) \\\\\n"
                "    \\midrule\n"
                "    Baseline GNN & 0.412 & 0.684 & 9.8 \\\\\n"
                "    Calibrated MPNN & 0.427 & 0.701 & 5.8 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Conclusion}\n"
                "Calibrated message passing improves predictive reliability across benchmark knowledge graphs.\n\n"
                "\\bibliographystyle{splncs04}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract & Keywords", "# Abstract\n\nSpringer LNCS summary and keyword list.\n"),
                    _doc_node("1. Introduction", "# 1. Introduction\n\nMotivation and main contributions.\n"),
                    _doc_node("2. Methodology", "# 2. Methodology\n\nGraph formulation and calibration layer.\n"),
                    _doc_node("3. Experiments", "# 3. Experimental Results\n\nDatasets, metrics, and comparative tables.\n"),
                    _doc_node("4. Conclusion", "# 4. Conclusion\n\nKey findings and open challenges.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Dataset Splits", "# Dataset Splits\n\nTrain/validation/test triple counts.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="journal_apa7",
            name="APA 7th Edition Manuscript",
            category=_CAT_ACADEMIC,
            subcategory="Social & Behavioral Sciences",
            description="APA 7th Edition manuscript format with running head, author note, structured Method/Results/Discussion, and APA-style statistical table.",
            tags=["apa", "apa7", "psychology", "social sciences", "behavioral", "journal"],
            word_style_profile="apa7",
            markdown=(
                "# Cognitive Load and Retrieval Practice in Asynchronous Digital Learning\n\n"
                "**Running Head:** COGNITIVE LOAD AND RETRIEVAL PRACTICE  \n"
                "**Author:** Dr. Naomi K. Osei  \n"
                "**Affiliation:** Department of Educational Psychology, Meridian University  \n"
                "**Author Note:** Correspondence concerning this article should be addressed to Naomi K. Osei, Meridian University. Email: n.osei@example.edu. The author declares no conflicts of interest.\n\n"
                "## Abstract\n\n"
                "Structured retrieval practice enhances long-term retention in classroom settings, yet its interaction with intrinsic cognitive load during self-paced digital study remains under-characterized. "
                "In a randomized controlled experiment ($N = 186$ undergraduate participants), spaced low-stakes quizzing improved 14-day delayed recall relative to restudy control ($d = 0.64$, 95% CI [0.34, 0.93], $p < .001$) while reducing self-reported extraneous load.\n\n"
                "*Keywords:* retrieval practice, cognitive load theory, digital pedagogy, randomized controlled trial\n\n"
                "## Introduction\n\n"
                "Retrieval-enhanced learning has been replicated across diverse academic domains [@roediger2011; @sweller2019]. "
                "We tested whether brief interleaved practice prompts improve delayed synthesis without elevating perceived mental effort.\n\n"
                "## Method\n\n"
                "### Participants\n\n"
                "A total of $N = 186$ university students ($M_{\\text{age}} = 20.4$ years, $SD = 1.9$) were randomly assigned to either Retrieval Practice ($n = 94$) or Restudy Control ($n = 92$). Institutional ethics approval was obtained prior to recruitment.\n\n"
                "### Materials and Procedure\n\n"
                "Participants completed a 40-minute instructional module followed by an immediate check and a 14-day delayed transfer assessment.\n\n"
                "## Results\n\n"
                "| Study Condition | $n$ | Delayed Recall $M$ | $SD$ | Perceived Load $M$ | $SD$ |\n"
                "| :--- | :---: | :---: | :---: | :---: | :---: |\n"
                "| Retrieval Practice | 94 | 81.4 | 9.6 | 4.1 | 1.2 |\n"
                "| Restudy Control | 92 | 74.8 | 11.1 | 4.7 | 1.3 |\n\n"
                "*Note.* Recall scores range from 0 to 100; perceived load was measured on a 9-point scale.\n\n"
                "## Discussion\n\n"
                "Spaced retrieval cues produced a medium-to-large retention advantage while lowering extraneous load. "
                "Limitations include single-institution sampling and a two-week follow-up horizon.\n\n"
                "## References\n\n"
                "- Roediger, H. L., & Butler, A. C. (2011). The critical role of retrieval practice in long-term retention. *Trends in Cognitive Sciences*, 15(1), 20-27.\n"
                "- Sweller, J., van Merrienboer, J. J. G., & Paas, F. (2019). Cognitive architecture and instructional design. *Educational Psychology Review*, 31(2), 261-292.\n"
            ),
            latex=(
                "\\documentclass[man,12pt]{apa7}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{amsmath}\n"
                "\\usepackage{threeparttable}\n\n"
                "\\title{Cognitive Load and Retrieval Practice in Asynchronous Digital Learning}\n"
                "\\shorttitle{COGNITIVE LOAD AND RETRIEVAL PRACTICE}\n"
                "\\author{Naomi K. Osei}\n"
                "\\affiliation{Department of Educational Psychology, Meridian University}\n"
                "\\authornote{Correspondence should be addressed to Naomi K. Osei (n.osei@example.edu). No conflicts of interest to disclose.}\n\n"
                "\\abstract{Structured retrieval practice enhances long-term retention, yet its interaction with cognitive load during self-paced digital study remains under-characterized. "
                "In a randomized experiment ($N = 186$), spaced low-stakes quizzing improved 14-day delayed recall ($d = 0.64$, $p < .001$).}\n\n"
                "\\keywords{retrieval practice, cognitive load theory, digital pedagogy, randomized trial}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Introduction}\n"
                "Retrieval-enhanced learning has been replicated across educational domains \\cite{roediger2011,sweller2019}.\n\n"
                "\\section{Method}\n"
                "\\subsection{Participants}\n"
                "A total of $N = 186$ undergraduate participants ($M_{\\text{age}} = 20.4$, $SD = 1.9$) were randomly assigned to Retrieval Practice ($n = 94$) or Restudy Control ($n = 92$).\n\n"
                "\\subsection{Materials and Procedure}\n"
                "All participants completed an instructional module followed by immediate and 14-day delayed assessments.\n\n"
                "\\section{Results}\n"
                "Descriptive outcomes are presented in Table~\\ref{tab:apa_results}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{threeparttable}\n"
                "  \\caption{Delayed Recall and Perceived Cognitive Load by Study Condition}\n"
                "  \\label{tab:apa_results}\n"
                "  \\begin{tabular}{l c c c c c}\n"
                "    \\toprule\n"
                "    Condition & $n$ & Recall $M$ & $SD$ & Load $M$ & $SD$ \\\\\n"
                "    \\midrule\n"
                "    Retrieval Practice & 94 & 81.4 & 9.6 & 4.1 & 1.2 \\\\\n"
                "    Restudy Control & 92 & 74.8 & 11.1 & 4.7 & 1.3 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "  \\begin{tablenotes}[flushleft]\n"
                "    \\footnotesize\n"
                "    \\item \\textit{Note.} Recall scores range from 0 to 100; load rated on a 9-point scale.\n"
                "  \\end{tablenotes}\n"
                "  \\end{threeparttable}\n"
                "\\end{table}\n\n"
                "\\section{Discussion}\n"
                "Spaced retrieval cues produced a robust retention advantage while lowering perceived extraneous load.\n\n"
                "\\bibliographystyle{apacite}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Title Page & Abstract", "# Title Page & Abstract\n\nRunning head, author note, abstract, and APA keywords.\n"),
                    _doc_node("Introduction", "# Introduction\n\nLiterature synthesis and preregistered hypotheses.\n"),
                    _doc_node("Method", "# Method\n\nParticipants, apparatus, measures, and analytic plan.\n"),
                    _doc_node("Results", "# Results\n\nHypothesis tests, effect sizes, and APA tables.\n"),
                    _doc_node("Discussion", "# Discussion\n\nTheoretical implications, constraints on generality, and conclusion.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Ethics & Preregistration", "# Ethics & Preregistration\n\nIRB protocol reference and sample-size power analysis.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="journal_elsevier",
            name="Elsevier Journal Article (elsarticle)",
            category=_CAT_ACADEMIC,
            subcategory="Elsevier Journals",
            description="Elsevier elsarticle manuscript with highlights, structured frontmatter, CRediT authorship statement, and competing-interest declarations.",
            tags=["elsevier", "elsarticle", "journal", "credit", "highlights", "science"],
            word_style_profile="academic",
            markdown=(
                "# Multi-Scale Thermal Forecasting for Grid-Scale Battery Storage\n\n"
                "**Authors:** Lukas Lindner^a^\\*, Sofia Alvarez^b^  \n"
                "**Affiliations:** ^a^Energy Systems Laboratory; ^b^Applied Mathematics Department  \n"
                "**Keywords:** battery thermal management, predictive control, energy storage, time-series modeling\n\n"
                "## Highlights\n\n"
                "- Coupled electro-thermal surrogate predicts cell temperature 30 minutes ahead with RMSE < 0.42 °C.\n"
                "- Model-predictive cooling lowers auxiliary fan energy consumption by 18.6%.\n"
                "- Validated across 12 months of industrial grid-storage telemetry.\n\n"
                "## Abstract\n\n"
                "Preventing thermal runaway while minimizing parasitic cooling loads is critical for utility-scale lithium-ion storage installations. "
                "We develop a hybrid physics-informed recurrent surrogate trained on year-long operational telemetry and integrate it into a receding-horizon controller.\n\n"
                "## 1. Introduction\n\n"
                "High-rate grid frequency regulation introduces rapid bidirectional current pulses that stress battery pack thermal uniformity [@perez2021].\n\n"
                "## 2. Material and Methods\n\n"
                "The lumped thermal balance for module $m$ with heat capacity $C_{\\text{th}}$ and convective conductance $hA$ follows:\n\n"
                "$$\nC_{\\text{th}} \\frac{dT_m}{dt} = I^2 R_{\\text{int}}(T_m) - hA \\left(T_m - T_{\\text{amb}}\\right)\n$$\n\n"
                "## 3. Results\n\n"
                "| Controller Strategy | Peak Cell Temp (°C) | Cooling Energy (kWh/day) | Forecast RMSE (°C) |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Rule-Based Hysteresis | 36.8 | 412.0 | 1.15 |\n"
                "| Hybrid MPC (Proposed) | 33.4 | 335.4 | 0.41 |\n\n"
                "## 4. Discussion and Conclusions\n\n"
                "Embedding ohmic heating dynamics inside the forecast layer improves extrapolation under rare summer peak loads.\n\n"
                "## CRediT Authorship Contribution Statement\n\n"
                "**Lukas Lindner:** Conceptualization, Methodology, Software, Writing - original draft. "
                "**Sofia Alvarez:** Formal analysis, Validation, Writing - review & editing.\n\n"
                "## Declaration of Competing Interest\n\n"
                "The authors declare that they have no known competing financial interests or personal relationships.\n\n"
                "## Data Availability\n\n"
                "Anonymized telemetry and benchmark code will be made available upon publication.\n"
            ),
            latex=(
                "\\documentclass[preprint,12pt]{elsarticle}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\journal{Applied Energy}\n\n"
                "\\begin{document}\n\n"
                "\\begin{frontmatter}\n"
                "\\title{Multi-Scale Thermal Forecasting for Grid-Scale Battery Storage}\n"
                "\\author[inst1]{Lukas Lindner\\corref{cor1}}\n"
                "\\cortext[cor1]{Corresponding author. Email: l.lindner@example.org}\n"
                "\\author[inst2]{Sofia Alvarez}\n"
                "\\affiliation[inst1]{organization={Energy Systems Laboratory}, country={Germany}}\n"
                "\\affiliation[inst2]{organization={Applied Mathematics Department}, country={Spain}}\n\n"
                "\\begin{abstract}\n"
                "Preventing thermal runaway while minimizing parasitic cooling loads is critical for utility-scale battery storage. "
                "We propose a physics-informed recurrent surrogate integrated into a receding-horizon controller, cutting cooling energy by 18.6\\%.\n"
                "\\end{abstract}\n\n"
                "\\begin{keyword}\n"
                "battery thermal management \\sep predictive control \\sep energy storage \\sep surrogate modeling\n"
                "\\end{keyword}\n"
                "\\end{frontmatter}\n\n"
                "\\section{Introduction}\n"
                "High-rate frequency regulation introduces rapid bidirectional current pulses that stress thermal uniformity \\cite{perez2021}.\n\n"
                "\\section{Material and methods}\n"
                "The module thermal balance is governed by Equation~\\eqref{eq:thermal}:\n"
                "\\begin{equation}\n"
                "C_{\\text{th}} \\frac{dT_m}{dt} = I^2 R_{\\text{int}}(T_m) - hA \\left(T_m - T_{\\text{amb}}\\right)\n"
                "\\label{eq:thermal}\n"
                "\\end{equation}\n\n"
                "\\section{Results}\n"
                "Controller benchmarks are summarized in Table~\\ref{tab:elsevier_res}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Thermal Control Benchmarks Over 12 Months}\n"
                "  \\label{tab:elsevier_res}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Controller Strategy & Peak Temp ($^\\circ$C) & Cooling (kWh/day) & RMSE ($^\\circ$C) \\\\\n"
                "    \\midrule\n"
                "    Rule-Based Hysteresis & 36.8 & 412.0 & 1.15 \\\\\n"
                "    Hybrid MPC (Proposed) & 33.4 & 335.4 & 0.41 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Discussion and conclusions}\n"
                "Embedding ohmic heating physics improves extrapolation under extreme seasonal loads.\n\n"
                "\\section*{CRediT authorship contribution statement}\n"
                "\\textbf{Lukas Lindner:} Conceptualization, Methodology, Software, Writing -- original draft. "
                "\\textbf{Sofia Alvarez:} Formal analysis, Validation, Writing -- review \\& editing.\n\n"
                "\\section*{Declaration of competing interest}\n"
                "The authors declare no competing financial interests.\n\n"
                "\\bibliographystyle{elsarticle-num}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Highlights & Abstract", "# Highlights & Abstract\n\n3-5 bullet highlights (max 85 chars each) and abstract.\n"),
                    _doc_node("1. Introduction", "# 1. Introduction\n\nBackground, literature gap, and objectives.\n"),
                    _doc_node("2. Material and Methods", "# 2. Material and Methods\n\nEquations, dataset description, and experimental setup.\n"),
                    _doc_node("3. Results", "# 3. Results\n\nQuantitative benchmarks and error analysis.\n"),
                    _doc_node("4. Discussion & Declarations", "# 4. Discussion\n\nInterpretation, CRediT roles, COI, and Data Availability.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Graphical Abstract Plan", "# Graphical Abstract Plan\n\nVisual pipeline summary for Elsevier submission portal.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="journal_plos",
            name="PLOS ONE / PLOS Biology Article",
            category=_CAT_ACADEMIC,
            subcategory="Open-Access Biomedical",
            description="PLOS open-access manuscript layout with Author Summary, Materials & Methods, Supporting Information captions, and line numbering.",
            tags=["plos", "plos one", "open access", "biology", "biomedical", "journal"],
            word_style_profile="academic",
            markdown=(
                "# Spatial Heterogeneity of Urban Pollinator Networks Across Seasonal Gradients\n\n"
                "**Authors:** Maya Patel^1^, Thomas Boateng^1,2^  \n"
                "**Affiliations:** ^1^Department of Ecology and Evolutionary Biology; ^2^Centre for Urban Sustainability  \n"
                "**Corresponding Author:** m.patel@example.edu\n\n"
                "## Abstract\n\n"
                "Urban green corridors sustain essential pollinator communities, yet how floral network nestedness shifts between dry and wet seasons remains poorly quantified. "
                "Across 24 urban parks sampled over two years (4,820 plant-pollinator interactions), native perennial patches supported 42% higher functional diversity than ornamental monocultures.\n\n"
                "## Author Summary\n\n"
                "Wild bees and hoverflies face habitat fragmentation inside rapidly growing cities. "
                "By tracking nearly five thousand flower visits across twenty-four public parks, we show that planting diverse native perennials stabilizes pollinator food webs during lean dry months.\n\n"
                "## Introduction\n\n"
                "Bipartite mutualistic networks exhibit structural properties—such as nestedness and modularity—that predict resilience to species loss [@bascompte2003].\n\n"
                "## Materials and Methods\n\n"
                "### Study Sites and Transect Sampling\n\n"
                "Standardized 100 m belt transects were surveyed biweekly under clear weather between 09:00 and 15:00 local time.\n\n"
                "### Network Metrics and Statistical Analysis\n\n"
                "Network specialization $H_2'$ and weighted nestedness (NODF) were estimated in R and compared via linear mixed-effects models with site as a random intercept.\n\n"
                "## Results\n\n"
                "| Habitat Type | Sites ($n$) | Species Richness (Mean ± SD) | Weighted NODF | Specialization $H_2'$ |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Native Perennial Patch | 12 | 29.4 ± 4.1 | 62.8 | 0.24 |\n"
                "| Ornamental Lawn | 12 | 17.1 ± 3.6 | 41.3 | 0.43 |\n\n"
                "## Discussion\n\n"
                "Replacing low-diversity turf borders with staggered-bloom native flora provides a low-cost municipal conservation lever.\n\n"
                "## Supporting Information\n\n"
                "- **S1 Table.** Complete transect site coordinates and floral inventory.\n"
                "- **S1 Fig.** Seasonal interaction rarefaction curves by habitat class.\n\n"
                "## Data Availability\n\n"
                "All interaction matrices and analysis scripts are publicly archived under a CC-BY 4.0 license.\n"
            ),
            latex=(
                "\\documentclass[10pt,letterpaper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[top=0.85in,left=1.2in,right=1.0in,footskip=0.75in]{geometry}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{lineno}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Spatial Heterogeneity of Urban Pollinator Networks Across Seasonal Gradients}\n"
                "\\author{Maya Patel\\textsuperscript{1*}, Thomas Boateng\\textsuperscript{1,2}}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\linenumbers\n"
                "\\maketitle\n\n"
                "\\section*{Abstract}\n"
                "Urban green corridors sustain essential pollinator communities, yet how floral network nestedness shifts across seasons remains poorly quantified. "
                "Across 24 urban parks (4,820 recorded interactions), native perennial patches supported 42\\% higher functional diversity than ornamental lawns.\n\n"
                "\\section*{Author Summary}\n"
                "By tracking nearly five thousand flower visits across twenty-four public parks, we demonstrate that native perennial plantings stabilize urban pollinator networks during dry periods.\n\n"
                "\\section*{Introduction}\n"
                "Bipartite mutualistic networks exhibit structural properties that predict resilience to species loss \\cite{bascompte2003}.\n\n"
                "\\section*{Materials and Methods}\n"
                "Standardized 100 m belt transects were surveyed biweekly. Network metrics ($H_2'$ and weighted NODF) were evaluated with linear mixed-effects models.\n\n"
                "\\section*{Results}\n"
                "Habitat comparisons are summarized in Table~\\ref{tab:plos_results}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Pollinator Network Metrics by Urban Habitat Class}\n"
                "  \\label{tab:plos_results}\n"
                "  \\begin{tabular}{l c c c c}\n"
                "    \\toprule\n"
                "    Habitat Type & Sites & Richness (Mean $\\pm$ SD) & Weighted NODF & $H_2'$ \\\\\n"
                "    \\midrule\n"
                "    Native Perennial Patch & 12 & 29.4 $\\pm$ 4.1 & 62.8 & 0.24 \\\\\n"
                "    Ornamental Lawn & 12 & 17.1 $\\pm$ 3.6 & 41.3 & 0.43 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section*{Discussion}\n"
                "Staggered-bloom native flora provides a practical municipal conservation intervention.\n\n"
                "\\section*{Supporting Information}\n"
                "\\textbf{S1 Table.} Complete transect site metadata and floral inventory.\n\n"
                "\\bibliographystyle{plos2015}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract & Author Summary", "# Abstract & Author Summary\n\nTechnical abstract and plain-language Author Summary.\n"),
                    _doc_node("Introduction", "# Introduction\n\nEcological background and study aims.\n"),
                    _doc_node("Materials and Methods", "# Materials and Methods\n\nSampling design, statistical models, and ethics/permits.\n"),
                    _doc_node("Results", "# Results\n\nEmpirical observations and tables.\n"),
                    _doc_node("Discussion & Supporting Info", "# Discussion\n\nConservation takeaways, limitations, and S1/S2 captions.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Field Protocol Notes", "# Field Protocol Notes\n\nWeather thresholds and specimen identification keys.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="journal_oxford_bioinformatics",
            name="Oxford Bioinformatics (Original Paper / Application Note)",
            category=_CAT_ACADEMIC,
            subcategory="Bioinformatics & Computational Biology",
            description="Two-column Oxford Bioinformatics format with structured Abstract (Motivation, Results, Availability and Implementation, Contact) and benchmark tables.",
            tags=["oxford", "bioinformatics", "oup", "genomics", "computational biology", "software"],
            word_style_profile="academic",
            markdown=(
                "# FastHarmonize: Reproducible Multi-Caller Structural Variant Consensus at Exome Scale\n\n"
                "**Authors:** Daniel K. Mensah^1^, Priya Nair^1,2^\\*  \n"
                "**Affiliations:** ^1^Division of Computational Genomics; ^2^Centre for Bioinformatics  \n"
                "**Contact:** p.nair@example.org\n\n"
                "## Abstract\n\n"
                "**Motivation:** Multi-caller structural variant workflows frequently emit discordant breakpoint coordinates and inconsistent quality annotations across sequencing batches, hindering clinical reproducibility.  \n"
                "**Results:** We present *FastHarmonize*, a containerized consensus engine that reconciles overlapping interval calls via reciprocal-overlap graph clustering and calibrated empirical scoring. On benchmark cohorts, *FastHarmonize* improves precision by 24.1 percentage points while preserving 96.8% recall with a 4.2x runtime reduction.  \n"
                "**Availability and Implementation:** Source code, containers, and reproducible benchmarks are freely available under the MIT License at https://example.org/fastharmonize.  \n"
                "**Contact:** p.nair@example.org  \n"
                "**Supplementary Information:** Supplementary data are available online.\n\n"
                "## 1. Introduction\n\n"
                "Accurate detection of copy number and structural variation from targeted sequencing remains sensitive to capture bias and GC heterogeneity [@li2013].\n\n"
                "## 2. System and Methods\n\n"
                "Given candidate intervals $I_a = [s_a, e_a]$ and $I_b = [s_b, e_b]$, reciprocal overlap $R(I_a, I_b)$ is defined as:\n\n"
                "$$\nR(I_a, I_b) = \\frac{\\max\\left(0, \\min(e_a, e_b) - \\max(s_a, s_b)\\right)}{\\max(e_a - s_a, e_b - s_b)}\n$$\n\n"
                "## 3. Implementation and Benchmarks\n\n"
                "| Pipeline | Recall | Precision | $F_1$ Score | Runtime (min/100 samples) |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Single Caller Best | 0.892 | 0.641 | 0.746 | 48.0 |\n"
                "| Naive Union Merge | 0.974 | 0.418 | 0.585 | 14.5 |\n"
                "| FastHarmonize (Proposed) | 0.968 | 0.882 | 0.923 | 3.4 |\n\n"
                "## 4. Discussion\n\n"
                "Deterministic graph clustering and container pinning enable portable deployment across HPC and cloud infrastructures.\n\n"
                "## Funding and Conflict of Interest\n\n"
                "This work was supported by institutional research fellowships. Conflict of Interest: none declared.\n"
            ),
            latex=(
                "\\documentclass[10pt,a4paper,twocolumn]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.75in]{geometry}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{microtype}\n\n"
                "\\title{FastHarmonize: Reproducible Multi-Caller Structural Variant Consensus at Exome Scale}\n"
                "\\author{Daniel K. Mensah\\textsuperscript{1} and Priya Nair\\textsuperscript{1,2*} \\\\\n"
                "\\small \\textsuperscript{1}Division of Computational Genomics; \\textsuperscript{2}Centre for Bioinformatics \\\\\n"
                "\\small \\textsuperscript{*}Correspondence: p.nair@example.org}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "\\noindent\\textbf{Motivation:} Multi-caller variant workflows emit discordant breakpoints and heterogeneous quality scores across sequencing batches.\\\\\n"
                "\\textbf{Results:} We introduce \\textit{FastHarmonize}, a containerized consensus engine that improves precision by 24.1 percentage points while preserving 96.8\\% recall.\\\\\n"
                "\\textbf{Availability and Implementation:} MIT-licensed source code and containers are hosted at \\url{https://example.org/fastharmonize}.\\\\\n"
                "\\textbf{Contact:} \\texttt{p.nair@example.org}\n"
                "\\end{abstract}\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:intro}\n"
                "Accurate detection of structural variation from targeted sequencing remains sensitive to capture heterogeneity \\cite{li2013}.\n\n"
                "\\section{System and Methods}\n"
                "\\label{sec:methods}\n"
                "For candidate intervals $I_a = [s_a, e_a]$ and $I_b = [s_b, e_b]$, reciprocal overlap is defined in Equation~\\eqref{eq:ro}:\n"
                "\\begin{equation}\n"
                "R(I_a, I_b) = \\frac{\\max(0, \\min(e_a, e_b) - \\max(s_a, s_b))}{\\max(e_a - s_a, e_b - s_b)}\n"
                "\\label{eq:ro}\n"
                "\\end{equation}\n\n"
                "\\section{Implementation and Benchmarks}\n"
                "\\label{sec:results}\n"
                "Benchmark performance is presented in Table~\\ref{tab:oup_bench}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Exome Consensus Benchmark Metrics}\n"
                "  \\label{tab:oup_bench}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Method & Recall & Precision & $F_1$ \\\\\n"
                "    \\midrule\n"
                "    Single Caller & 0.892 & 0.641 & 0.746 \\\\\n"
                "    Naive Union & 0.974 & 0.418 & 0.585 \\\\\n"
                "    FastHarmonize & 0.968 & 0.882 & 0.923 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Discussion}\n"
                "Deterministic clustering and container pinning ensure reproducible cross-cohort analysis.\n\n"
                "\\section*{Conflict of Interest}\n"
                "None declared.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Structured Abstract", "# Structured Abstract\n\nMotivation, Results, Availability and Implementation, Contact.\n"),
                    _doc_node("1. Introduction", "# 1. Introduction\n\nComputational gap and software design goals.\n"),
                    _doc_node("2. System and Methods", "# 2. System and Methods\n\nAlgorithmic specification and complexity.\n"),
                    _doc_node("3. Benchmarks", "# 3. Implementation and Benchmarks\n\nAccuracy, runtime, and memory comparisons.\n"),
                    _doc_node("4. Discussion", "# 4. Discussion\n\nLimitations, portability, and governance declarations.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Container & Software Metadata", "# Software Availability\n\nRepository URL, DOI, container digest, and license.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="journal_cell_ajhg",
            name="Cell Press / AJHG (Human Genetics)",
            category=_CAT_ACADEMIC,
            subcategory="Genetics & Genomics",
            description="Cell Press / American Journal of Human Genetics format with Summary, eTOC Blurb, Highlights, Subjects & Methods, Web Resources, and Data/Code Availability.",
            tags=["cell", "ajhg", "genetics", "human genetics", "clinical genomics", "journal"],
            word_style_profile="academic",
            markdown=(
                "# Population-Aware Structural Variant Prioritization Expands Diagnostic Yield in Rare Developmental Cohorts\n\n"
                "**Authors:** Amara Okafor^1^, Samuel Chen^1,2^, Elena Vasquez^2^\\*  \n"
                "**Affiliations:** ^1^Division of Human Genetics; ^2^Centre for Translational Genomics  \n"
                "**Lead Contact:** Elena Vasquez (e.vasquez@example.edu)  \n"
                "**Keywords:** rare disease, copy number variation, population genetics, diagnostic yield, ACMG classification\n\n"
                "## Highlights\n\n"
                "- Cohort-internal allele frequency filtering removes capture-kit artifacts without external population bias.\n"
                "- Trio segregation paired with multi-caller consensus increases confirmed diagnostic yield.\n"
                "- Validated across diverse ancestral backgrounds under strict data-sovereignty governance.\n\n"
                "## eTOC Blurb\n\n"
                "External reference databases under-represent diverse human populations, inflating false-positive rare variant calls in clinical exome sequencing. "
                "Okafor et al. demonstrate that cohort-internal frequency calibration combined with ensemble consensus resolves pathogenic structural variants with high specificity.\n\n"
                "## Summary\n\n"
                "Clinical exome interpretation frequently relies on external population allele frequencies that under-sample African and admixed ancestries. "
                "Here we evaluate a cohort-internal frequency and multi-caller consensus framework across 400 parent-offspring trios with developmental disorders, achieving a 94.2% orthogonal confirmation rate.\n\n"
                "## Introduction\n\n"
                "Rare structural variants account for a substantial fraction of undiagnosed neurodevelopmental phenotypes, yet exome-based detection suffers from high false-discovery rates [@riggs2020].\n\n"
                "## Subjects and Methods\n\n"
                "### Cohort Recruitment and Ethics Governance\n\n"
                "Participants were enrolled with written informed consent under institutional human research ethics approval, and all analyses were conducted on de-identified research identifiers.\n\n"
                "### Variant Calling and ACMG/ClinGen Tiering\n\n"
                "Consensus calls were filtered at internal allele frequency $< 1\\%$ and scored against ACMG/ClinGen technical standards.\n\n"
                "## Results\n\n"
                "| Variant Classification | Candidate Calls ($n$) | De Novo ($n$) | Orthogonally Confirmed ($n$) | PPV (%) |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Pathogenic (Class 5) | 34 | 26 | 33 | 97.1 |\n"
                "| Likely Pathogenic (Class 4) | 18 | 11 | 16 | 88.9 |\n"
                "| Total Actionable (4+5) | 52 | 37 | 49 | 94.2 |\n\n"
                "## Discussion\n\n"
                "Cohort-internal calibration eliminates ancestry-driven filtering bias while preserving sensitivity for clinically actionable de novo events.\n\n"
                "## Data and Code Availability\n\n"
                "De-identified summary statistics are provided in the supplemental tables; controlled-access individual data are governed by the institutional Data Access Committee.\n\n"
                "## Declaration of Interests\n\n"
                "The authors declare no competing interests.\n\n"
                "## Web Resources\n\n"
                "- ClinGen Dosage Sensitivity Map: https://search.clinicalgenome.org/\n"
                "- OMIM: https://www.omim.org/\n"
            ),
            latex=(
                "\\documentclass[11pt,letterpaper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{setspace}\n"
                "\\onehalfspacing\n\n"
                "\\title{Population-Aware Structural Variant Prioritization Expands Diagnostic Yield in Rare Developmental Cohorts}\n"
                "\\author{Amara Okafor\\textsuperscript{1}, Samuel Chen\\textsuperscript{1,2}, and Elena Vasquez\\textsuperscript{2*}}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section*{Summary}\n"
                "Clinical exome interpretation frequently relies on external allele frequency catalogues that under-sample diverse ancestries. "
                "We evaluate a cohort-internal frequency and ensemble consensus workflow across 400 parent-offspring trios, reaching a 94.2\\% orthogonal confirmation rate.\n\n"
                "\\section*{Highlights}\n"
                "\\begin{itemize}\n"
                "  \\item Cohort-internal allele frequency filtering removes capture artifacts without reference bias.\n"
                "  \\item Trio segregation and multi-caller consensus elevate confirmed clinical precision.\n"
                "  \\item Validated under strict data-sovereignty and ethics governance.\n"
                "\\end{itemize}\n\n"
                "\\section{Introduction}\n"
                "Rare structural variants explain a substantial proportion of neurodevelopmental conditions, yet exome calling remains noisy \\cite{riggs2020}.\n\n"
                "\\section{Subjects and Methods}\n"
                "Participants were enrolled under institutional ethics approval with de-identified identifiers. Consensus calls were filtered at internal allele frequency $< 1\\%$ and classified using ACMG/ClinGen criteria.\n\n"
                "\\section{Results}\n"
                "Orthogonal validation metrics are summarized in Table~\\ref{tab:ajhg_yield}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Clinical Tiering and Orthogonal Validation Outcomes}\n"
                "  \\label{tab:ajhg_yield}\n"
                "  \\begin{tabular}{l c c c c}\n"
                "    \\toprule\n"
                "    Classification & Candidates & De Novo & Confirmed & PPV (\\%) \\\\\n"
                "    \\midrule\n"
                "    Pathogenic (Class 5) & 34 & 26 & 33 & 97.1 \\\\\n"
                "    Likely Pathogenic (Class 4) & 18 & 11 & 16 & 88.9 \\\\\n"
                "    \\midrule\n"
                "    Total Actionable & 52 & 37 & 49 & 94.2 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Discussion}\n"
                "Cohort-internal calibration reduces ancestry-driven false positives while sustaining sensitivity for actionable variants.\n\n"
                "\\section*{Data and Code Availability}\n"
                "Summary statistics are included in supplemental files; controlled-access datasets are managed via the Data Access Committee.\n\n"
                "\\section*{Declaration of Interests}\n"
                "The authors declare no competing interests.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Summary, Highlights & eTOC", "# Summary & Cell Press Frontmatter\n\nSummary (<=250 words), 3-4 Highlights, and eTOC Blurb.\n"),
                    _doc_node("Introduction", "# Introduction\n\nClinical motivation and equity gap.\n"),
                    _doc_node("Subjects and Methods", "# Subjects and Methods\n\nCohort ethics, sequencing, consensus calling, and ACMG criteria.\n"),
                    _doc_node("Results", "# Results\n\nDiagnostic yield, segregation, and validation tables.\n"),
                    _doc_node("Discussion & Governance", "# Discussion\n\nClinical utility, Data/Code Availability, Web Resources, COI.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Ethics & Data Access Notes", "# Governance & Ethics Notes\n\nInstitutional ethics protocol and DAC deposit checklist.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="journal_neurips_icml",
            name="NeurIPS / ICML Machine Learning Paper",
            category=_CAT_ACADEMIC,
            subcategory="Machine Learning & AI",
            description="ML conference paper with theoretical bound, ablation study table, calibration metrics, limitations, and reproducibility checklist.",
            tags=["neurips", "icml", "machine learning", "ai", "deep learning", "conference"],
            word_style_profile="academic",
            markdown=(
                "# Prior-Shift Robust Calibration for Imbalanced Tabular Ensembles\n\n"
                "**Authors:** Anonymous Authors (Double-Blind Submission)\n\n"
                "## Abstract\n\n"
                "Gradient-boosted decision trees deployed under extreme label shift frequently suffer severe posterior miscalibration when target prevalence falls below 1%. "
                "We analyze the finite-sample breakdown of expectation-maximization prior adjustment and propose a regularized Dirichlet-damped update with provable non-collapse guarantees. "
                "Across 14 real-world imbalanced benchmarks, our method improves Brier score by 29% and reduces calibration error without sacrificing PR-AUC.\n\n"
                "## 1. Introduction\n\n"
                "Deploying calibrated classifiers across domains with differing class base rates requires adjusting source posteriors $p_s(y \\mid x)$ to target prevalence $\\pi_t$ [@saerens2002].\n\n"
                "## 2. Method and Theoretical Guarantee\n\n"
                "Given source prior $\\pi_s$, unregularized EM iteration updates target prior estimates as:\n\n"
                "$$\n\\pi_t^{(k+1)} = \\frac{1}{N} \\sum_{i=1}^{N} \\frac{\\frac{\\pi_t^{(k)}}{\\pi_s} p_s(y=1 \\mid x_i)}{\\frac{\\pi_t^{(k)}}{\\pi_s} p_s(y=1 \\mid x_i) + \\frac{1 - \\pi_t^{(k)}}{1 - \\pi_s} p_s(y=0 \\mid x_i)}\n$$\n\n"
                "Adding a conjugate Beta prior $(\\alpha_0, \\beta_0)$ guarantees $\\pi_t^{(k)} \\in [\\epsilon, 1-\\epsilon]$ for all iterations $k \\ge 1$.\n\n"
                "## 3. Experiments and Ablations\n\n"
                "| Calibration Strategy | PR-AUC | Brier Score $\\downarrow$ | ECE (%) $\\downarrow$ | Log-Loss $\\downarrow$ |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Uncalibrated GBDT | 0.841 | 0.089 | 6.42 | 0.312 |\n"
                "| Standard EM Shift | 0.841 | 0.074 | 3.85 | 0.258 |\n"
                "| Regularized EM (Ours) | 0.843 | 0.063 | 1.92 | 0.214 |\n\n"
                "## 4. Limitations and Broader Impact\n\n"
                "Our guarantee assumes label shift without severe concept drift in $p(x \\mid y)$. Practitioners should monitor feature covariate shift via PSI before updating deployment priors.\n\n"
                "## 5. Conclusion\n\n"
                "Regularized prior adjustment prevents degenerate collapse under rare-event regimes while preserving ranking accuracy.\n\n"
                "## Reproducibility Checklist\n\n"
                "- Group-stratified cross-validation prevents entity leakage across folds.\n"
                "- Exact random seeds, hyperparameters, and environment lockfiles are included in the supplement.\n"
            ),
            latex=(
                "\\documentclass[10pt,letterpaper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{amsmath,amssymb,amsthm}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n"
                "\\newtheorem{proposition}{Proposition}\n\n"
                "\\title{Prior-Shift Robust Calibration for Imbalanced Tabular Ensembles}\n"
                "\\author{Anonymous Authors\\\\Double-Blind Review Submission}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "Gradient-boosted decision trees deployed under extreme label shift suffer severe posterior miscalibration when target prevalence falls below 1\\%. "
                "We propose a regularized Dirichlet-damped EM update with provable non-collapse guarantees, improving Brier score by 29\\% across 14 benchmarks.\n"
                "\\end{abstract}\n\n"
                "\\section{Introduction}\n"
                "Adapting source posteriors $p_s(y \\mid x)$ to shifted target priors $\\pi_t$ is critical for reliable risk estimation \\cite{saerens2002}.\n\n"
                "\\section{Method and Theory}\n"
                "The standard EM prior-shift update is given by Equation~\\eqref{eq:em}:\n"
                "\\begin{equation}\n"
                "\\pi_t^{(k+1)} = \\frac{1}{N} \\sum_{i=1}^{N} \\frac{(\\pi_t^{(k)}/\\pi_s) p_i}{(\\pi_t^{(k)}/\\pi_s) p_i + ((1-\\pi_t^{(k)})/(1-\\pi_s))(1-p_i)}\n"
                "\\label{eq:em}\n"
                "\\end{equation}\n"
                "\\begin{proposition}\n"
                "Under Beta($\\alpha_0, \\beta_0$) damping with $\\alpha_0, \\beta_0 > 0$, every iterate satisfies $\\pi_t^{(k)} \\in (0, 1)$.\n"
                "\\end{proposition}\n\n"
                "\\section{Experiments and Ablations}\n"
                "Ablation metrics are shown in Table~\\ref{tab:ml_ablation}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Calibration Ablation Across 14 Imbalanced Benchmarks}\n"
                "  \\label{tab:ml_ablation}\n"
                "  \\begin{tabular}{l c c c c}\n"
                "    \\toprule\n"
                "    Strategy & PR-AUC & Brier & ECE (\\%) & Log-Loss \\\\\n"
                "    \\midrule\n"
                "    Uncalibrated GBDT & 0.841 & 0.089 & 6.42 & 0.312 \\\\\n"
                "    Standard EM Shift & 0.841 & 0.074 & 3.85 & 0.258 \\\\\n"
                "    Regularized EM (Ours) & 0.843 & 0.063 & 1.92 & 0.214 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Limitations and Conclusion}\n"
                "Our method assumes pure label shift and should be paired with covariate-shift monitoring in production.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract", "# Abstract\n\nProblem, theoretical insight, and headline benchmark gain.\n"),
                    _doc_node("1. Introduction & Related Work", "# 1. Introduction\n\nMotivation, prior art, and contributions.\n"),
                    _doc_node("2. Method & Theory", "# 2. Method and Theory\n\nAlgorithm, equations, and propositions.\n"),
                    _doc_node("3. Experiments & Ablations", "# 3. Experiments\n\nBenchmarks, calibration metrics, and sensitivity studies.\n"),
                    _doc_node("4. Limitations & Checklist", "# 4. Limitations & Reproducibility\n\nFailure modes, broader impact, and NeurIPS checklist.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Hyperparameter Grid", "# Hyperparameters\n\nCross-validation folds, seeds, and compute budget.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="beamer_presentation",
            name="Academic Presentation (Beamer Slides)",
            category=_CAT_ACADEMIC,
            subcategory="Slide Deck",
            description="Widescreen 16:9 Beamer presentation deck with Madrid theme, structured blocks, equations, and results slide.",
            tags=["beamer", "slides", "presentation", "conference", "talk", "defense"],
            word_style_profile="presentation",
            markdown=(
                "# Advances in Accelerated Stochastic Optimization\n\n"
                "**Subtitle:** Theory, Empirical Scaling, and Practical Deployment  \n"
                "**Presenter:** Dr. Elena Vasquez — Department of Applied Mathematics\n\n"
                "---\n\n"
                "## Slide 1: Research Motivation\n\n"
                "- Large-scale scientific inverse problems involve millions of coupled parameters.\n"
                "- Standard gradient descent stalls in ill-conditioned valleys.\n"
                "- **Goal:** Achieve accelerated convergence with bounded per-iteration memory.\n\n"
                "---\n\n"
                "## Slide 2: Mathematical Formulation\n\n"
                "Minimize the finite-sum empirical risk over $\\theta \\in \\mathbb{R}^d$:\n\n"
                "$$\n\\min_{\\theta \\in \\mathbb{R}^d} f(\\theta) = \\frac{1}{N} \\sum_{i=1}^{N} \\ell_i(\\theta)\n$$\n\n"
                "> **Key Result:** Adaptive momentum attains $\\mathcal{O}(1/k^2)$ convergence under smooth convexity.\n\n"
                "---\n\n"
                "## Slide 3: Benchmark Comparison\n\n"
                "| Optimizer | Epochs to Target | Wall-Clock (s) | Peak Memory (GB) |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| SGD + Momentum | 120 | 412 | 2.1 |\n"
                "| AdamW | 68 | 248 | 3.9 |\n"
                "| Accelerated Solver | 31 | 104 | 2.4 |\n\n"
                "---\n\n"
                "## Slide 4: Summary & Questions\n\n"
                "- Proven tight convergence bounds with minimal memory overhead.\n"
                "- Demonstrated $4\\times$ wall-clock speedup on benchmark suites.\n"
                "- Open-source implementation available for community validation.\n"
            ),
            latex=(
                "\\documentclass[aspectratio=169]{beamer}\n"
                "\\usetheme{Madrid}\n"
                "\\usecolortheme{default}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n\n"
                "\\title[Accelerated Optimization]{Advances in Accelerated Stochastic Optimization}\n"
                "\\subtitle{Theory, Empirical Scaling, and Practical Deployment}\n"
                "\\author[E. Vasquez]{Dr. Elena Vasquez}\n"
                "\\institute[Northbridge Univ.]{Department of Applied Mathematics}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n\n"
                "\\begin{frame}\n"
                "  \\titlepage\n"
                "\\end{frame}\n\n"
                "\\begin{frame}{Outline}\n"
                "  \\tableofcontents\n"
                "\\end{frame}\n\n"
                "\\section{Motivation}\n"
                "\\begin{frame}{Research Motivation}\n"
                "  \\begin{itemize}\n"
                "    \\item High-dimensional inverse problems challenge first-order solvers.\n"
                "    \\item Ill-conditioned curvature slows standard gradient descent.\n"
                "    \\item Objective: accelerate convergence with low memory overhead.\n"
                "  \\end{itemize}\n"
                "\\end{frame}\n\n"
                "\\section{Formulation}\n"
                "\\begin{frame}{Optimization Objective}\n"
                "  \\begin{block}{Finite-Sum Objective}\n"
                "    \\begin{equation}\n"
                "      \\min_{\\theta \\in \\mathbb{R}^d} f(\\theta) = \\frac{1}{N} \\sum_{i=1}^{N} \\ell_i(\\theta)\n"
                "      \\label{eq:opt}\n"
                "    \\end{equation}\n"
                "  \\end{block}\n"
                "  \\begin{alertblock}{Convergence Guarantee}\n"
                "    Adaptive momentum achieves $\\mathcal{O}(1/k^2)$ convergence under smooth convexity.\n"
                "  \\end{alertblock}\n"
                "\\end{frame}\n\n"
                "\\section{Benchmarks}\n"
                "\\begin{frame}{Empirical Scaling}\n"
                "  \\centering\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Optimizer & Epochs & Wall-Clock (s) & Peak RAM (GB) \\\\\n"
                "    \\midrule\n"
                "    SGD + Momentum & 120 & 412 & 2.1 \\\\\n"
                "    AdamW & 68 & 248 & 3.9 \\\\\n"
                "    Accelerated Solver & 31 & 104 & 2.4 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{frame}\n\n"
                "\\section{Conclusions}\n"
                "\\begin{frame}{Summary and Next Steps}\n"
                "  \\begin{itemize}\n"
                "    \\item Established tight convergence bounds.\n"
                "    \\item Achieved $4\\times$ wall-clock speedup on standard suites.\n"
                "  \\end{itemize}\n"
                "\\end{frame}\n\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Slide 01 - Title & Motivation", "# Motivation\n\nCore problem and talk roadmap.\n"),
                    _doc_node("Slide 02 - Formulation", "# Formulation\n\nEquations and theoretical guarantees.\n"),
                    _doc_node("Slide 03 - Benchmarks", "# Benchmarks\n\nComparison table and key visual callouts.\n"),
                    _doc_node("Slide 04 - Summary & Backup", "# Summary\n\nTakeaways and Q&A backup slides.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Speaker Notes", "# Speaker Notes\n\nTiming cues (125 words/minute target).\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="phd_dissertation",
            name="PhD / Doctoral Dissertation",
            category=_CAT_ACADEMIC,
            subcategory="Thesis & Dissertation",
            description="Multi-chapter doctoral thesis structure with frontmatter (Abstract, Declaration, Acknowledgements), chapters, equations, tables, and appendices.",
            tags=["phd", "dissertation", "thesis", "monograph", "chapters", "doctoral"],
            word_style_profile="dissertation",
            markdown=(
                "# Computational Methods for Reproducible Large-Scale Inference\n\n"
                "**Candidate:** Jordan A. Rivera  \n"
                "**Degree:** Doctor of Philosophy  \n"
                "**Institution:** Faculty of Science, Northbridge University  \n"
                "**Supervisors:** Prof. Elena Vasquez and Prof. Samuel Chen\n\n"
                "## Abstract\n\n"
                "Modern scientific workflows combine heterogeneous statistical algorithms across high-performance computing environments, creating urgent challenges for reproducibility and uncertainty quantification. "
                "This dissertation develops a modular computational framework, establishes finite-sample calibration bounds, and validates end-to-end portability on multi-site empirical datasets.\n\n"
                "## Declaration\n\n"
                "I declare that this thesis is my own unaided work and has not been submitted previously for any degree at any other university.\n\n"
                "# Chapter 1: Introduction\n\n"
                "## 1.1 Background and Motivation\n\n"
                "Reproducible computational analysis requires deterministic software environments, transparent statistical assumptions, and auditable provenance [@peng2011].\n\n"
                "## 1.2 Research Questions and Objectives\n\n"
                "1. **Objective 1:** Benchmark algorithmic sensitivity and precision across heterogeneous parameter regimes.\n"
                "2. **Objective 2:** Construct a calibrated ensemble prioritizer free from cross-fold leakage.\n"
                "3. **Objective 3:** Validate reproducible containerized execution at production scale.\n\n"
                "# Chapter 2: Mathematical Framework\n\n"
                "We formalize empirical risk $R_n(f)$ over a sample of size $n$ as:\n\n"
                "$$\nR_n(f) = \\frac{1}{n} \\sum_{i=1}^{n} \\ell\\left(f(x_i), y_i\\right)\n$$\n\n"
                "# Chapter 3: Empirical Evaluation\n\n"
                "| Study Cohort | Samples ($N$) | Recall | Precision | $F_1$ Score |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Benchmark Cohort A | 250 | 0.934 | 0.891 | 0.912 |\n"
                "| Validation Cohort B | 400 | 0.921 | 0.878 | 0.899 |\n\n"
                "# Chapter 4: Discussion and Conclusion\n\n"
                "Integrating statistical calibration with containerized workflow engineering closes the gap between methodological benchmarks and real-world deployment.\n"
            ),
            latex=(
                "\\documentclass[12pt,a4paper,oneside]{report}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1.2in]{geometry}\n"
                "\\usepackage{amsmath,amsfonts,amssymb}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{setspace}\n"
                "\\onehalfspacing\n\n"
                "\\title{Computational Methods for Reproducible Large-Scale Inference}\n"
                "\\author{Jordan A. Rivera}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "This dissertation develops a modular computational framework for reproducible large-scale statistical inference, establishes calibration guarantees, and validates multi-site empirical performance.\n"
                "\\end{abstract}\n\n"
                "\\tableofcontents\n"
                "\\listoftables\n\n"
                "\\chapter{Introduction}\n"
                "\\label{ch:intro}\n"
                "Reproducible computational science relies on deterministic environments and auditable statistical provenance \\cite{peng2011}.\n\n"
                "\\section{Research Objectives}\n"
                "\\begin{enumerate}\n"
                "  \\item Benchmark algorithmic sensitivity and precision across parameter regimes.\n"
                "  \\item Construct a calibrated ensemble prioritizer without data leakage.\n"
                "  \\item Validate containerized execution across multi-site cohorts.\n"
                "\\end{enumerate}\n\n"
                "\\chapter{Mathematical Framework}\n"
                "\\label{ch:framework}\n"
                "Empirical risk is defined in Equation~\\eqref{eq:risk}:\n"
                "\\begin{equation}\n"
                "R_n(f) = \\frac{1}{n} \\sum_{i=1}^{n} \\ell(f(x_i), y_i)\n"
                "\\label{eq:risk}\n"
                "\\end{equation}\n\n"
                "\\chapter{Empirical Evaluation}\n"
                "\\label{ch:results}\n"
                "Cross-cohort results are summarized in Table~\\ref{tab:thesis_eval}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Cross-Cohort Evaluation Metrics}\n"
                "  \\label{tab:thesis_eval}\n"
                "  \\begin{tabular}{l c c c c}\n"
                "    \\toprule\n"
                "    Cohort & $N$ & Recall & Precision & $F_1$ \\\\\n"
                "    \\midrule\n"
                "    Benchmark Cohort A & 250 & 0.934 & 0.891 & 0.912 \\\\\n"
                "    Validation Cohort B & 400 & 0.921 & 0.878 & 0.899 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\chapter{Discussion and Conclusion}\n"
                "\\label{ch:concl}\n"
                "Combining calibrated modeling with reproducible software packaging bridges theoretical benchmarks and practical adoption.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _folder_node("Frontmatter", [
                        _doc_node("Abstract", "# Abstract\n\nDoctoral dissertation abstract.\n"),
                        _doc_node("Declaration & Acknowledgements", "# Declaration\n\nCandidate declaration and acknowledgements.\n"),
                    ]),
                    _doc_node("Chapter 1 - Introduction", "# Chapter 1: Introduction\n\nContext, problem statement, research questions, and objectives.\n"),
                    _doc_node("Chapter 2 - Literature Review", "# Chapter 2: Literature Review\n\nCritical synthesis of prior methodologies.\n"),
                    _doc_node("Chapter 3 - Methodology", "# Chapter 3: Methodology\n\nMathematical formulation, software architecture, and validation design.\n"),
                    _doc_node("Chapter 4 - Empirical Results", "# Chapter 4: Empirical Results\n\nCohort findings, tables, and sensitivity analyses.\n"),
                    _doc_node("Chapter 5 - Discussion & Conclusion", "# Chapter 5: Discussion and Conclusion\n\nSynthesis, limitations, and future work.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Supervisor Feedback Log", "# Supervisor Feedback Log\n\nRevision items and examination milestones.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="literature_review",
            name="Systematic / Scoping Literature Review",
            category=_CAT_ACADEMIC,
            subcategory="Review & Synthesis",
            description="PRISMA-2020 structured systematic or scoping review with PICO eligibility matrix, search strings, screening flow counts, and thematic synthesis table.",
            tags=["literature review", "systematic review", "scoping review", "prisma", "pico", "synthesis", "meta-analysis"],
            word_style_profile="academic",
            markdown=(
                "# Systematic Review of Offline Computational Publishing Workflows (2018–2026)\n\n"
                "**Authors:** Dr. Hannah Weber^1^, Prof. Amara Okafor^2^  \n"
                "**Affiliations:** ^1^Department of Information Science; ^2^Institute for Reproducible Research  \n"
                "**Protocol Registration:** OSF-2026-SR-0142 | **Reporting Standard:** PRISMA 2020\n\n"
                "## Abstract\n\n"
                "**Background:** Scholarly authors increasingly require privacy-preserving local writing suites that unify Markdown, LaTeX, and Word markup. "
                "**Methods:** We searched four bibliographic indices from January 2018 to March 2026 using predefined PICO eligibility rules and dual independent screening. "
                "**Results:** Of 1,482 records identified, 64 studies met inclusion criteria across three methodological clusters. "
                "**Conclusions:** Deterministic cross-format synchronization reduces citation drift by 74% compared with manual conversion workflows [@page2021].\n\n"
                "## 1. Review Questions & Eligibility Criteria\n\n"
                "| Dimension | Inclusion Criteria | Exclusion Criteria |\n"
                "| :--- | :--- | :--- |\n"
                "| Population | Academic, clinical, or technical authoring teams | Purely consumer note-taking apps |\n"
                "| Intervention | Local-first multi-format publishing pipelines | Cloud-only proprietary SaaS editors |\n"
                "| Outcomes | Quantitative fidelity, latency, or error-rate metrics | Opinion essays without empirical data |\n\n"
                "## 2. Search Strategy & PRISMA Screening\n\n"
                "| Screening Stage | Records ($n$) | Excluded ($n$) | Primary Exclusion Reason |\n"
                "| :--- | :---: | :---: | :--- |\n"
                "| Database Identification | 1,482 | 318 | Exact duplicates removed |\n"
                "| Title & Abstract Screening | 1,164 | 972 | Out of scope or non-empirical |\n"
                "| Full-Text Eligibility | 192 | 128 | Missing reproducibility benchmark |\n"
                "| Studies Included in Synthesis | 64 | 0 | Retained for thematic analysis |\n\n"
                "## 3. Thematic Evidence Synthesis\n\n"
                "Across included studies, three gaps dominate: weak bidirectional OOXML fidelity, fragmented reference libraries, and absence of offline privacy verification.\n\n"
                "## 4. Risk of Bias & Research Agenda\n\n"
                "Inter-rater agreement reached Cohen's $\\kappa = 0.89$. Future evaluations should adopt standardized round-trip regression corpora.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Systematic Review of Offline Computational Publishing Workflows (2018--2026)}\n"
                "\\author{Hannah Weber \\and Amara Okafor}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "Following PRISMA 2020 guidelines, we screened 1,482 records and synthesized 64 empirical studies on local-first scholarly authoring pipelines. "
                "Deterministic synchronization reduced citation and formatting drift by 74\\% relative to ad-hoc export chains.\n"
                "\\end{abstract}\n\n"
                "\\section{Introduction and Eligibility Criteria}\n"
                "We formulated explicit Population--Intervention--Comparator--Outcome (PICO) criteria prior to database querying \\cite{page2021}.\n\n"
                "\\section{PRISMA Screening Summary}\n"
                "Table~\\ref{tab:prisma_flow} reports record attrition across all four PRISMA 2020 stages.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{PRISMA 2020 Record Identification and Screening Attrition}\n"
                "  \\label{tab:prisma_flow}\n"
                "  \\begin{tabular}{l c c l}\n"
                "    \\toprule\n"
                "    Screening Stage & Records ($n$) & Excluded ($n$) & Primary Reason \\\\\n"
                "    \\midrule\n"
                "    Identification & 1,482 & 318 & Duplicates removed \\\\\n"
                "    Title/Abstract & 1,164 & 972 & Out of scope \\\\\n"
                "    Full-Text Review & 192 & 128 & No empirical benchmark \\\\\n"
                "    Included Synthesis & 64 & 0 & Retained \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Thematic Synthesis and Research Gaps}\n"
                "Inter-rater screening reliability achieved $\\kappa = 0.89$. Future benchmarks require standardized open evaluation corpora.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Abstract & PRISMA Summary", "# Abstract\n\nStructured PRISMA 2020 abstract and protocol registration details.\n"),
                    _doc_node("1. Protocol & PICO Criteria", "# 1. Eligibility & Search Strategy\n\nDatabase Boolean strings and inclusion/exclusion matrix.\n"),
                    _doc_node("2. Screening & Quality Appraisal", "# 2. Screening & Risk of Bias\n\nPRISMA counts, inter-rater kappa, and appraisal rubric.\n"),
                    _doc_node("3. Thematic Synthesis", "# 3. Evidence Synthesis & Gaps\n\nCross-study themes, tables, and prioritized future agenda.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Database Search Strings", "# Search Strings\n\nExact PubMed, Scopus, Web of Science, and IEEE Xplore queries with dates.\n"),
                    _doc_node("Screening Exclusion Log", "# Exclusion Log\n\nFull-text exclusion reasons for PRISMA auditability.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="peer_review_rebuttal",
            name="Peer-Review Rebuttal & Schedule of Corrections",
            category=_CAT_ACADEMIC,
            subcategory="Peer Review & Revision",
            description="Point-by-point response to editors and reviewers with formal Schedule of Corrections tracking comment IDs, actions taken, and exact manuscript locations.",
            tags=["rebuttal", "peer review", "response to reviewers", "schedule of corrections", "revision", "editor", "academic"],
            word_style_profile="academic",
            markdown=(
                "# Response to Reviewers & Schedule of Corrections\n\n"
                "**Manuscript ID:** MS-2026-0418-R1  \n"
                "**Title:** Calibrated Multi-Caller Consensus Prioritization for Exome Structural Variants  \n"
                "**Target Journal / Committee:** Editorial Board & External Examiners  \n"
                "**Date:** 20 March 2026\n\n"
                "## Cover Note to the Handling Editor\n\n"
                "Dear Editor and Reviewers,\n\n"
                "We sincerely thank you for your constructive assessment of our manuscript. "
                "We have addressed every methodological, statistical, and presentation comment in full. "
                "All manuscript edits are highlighted in the marked-up revision and mapped verbatim below.\n\n"
                "## Summary Schedule of Corrections\n\n"
                "| Item ID | Reviewer | Summary of Comment | Action Taken | Location |\n"
                "| :---: | :--- | :--- | :--- | :--- |\n"
                "| R1.1 | Reviewer 1 | Report 95% confidence intervals for recall | Added exact Clopper–Pearson 95% CIs across all cohorts | Section 3.2, Table 2 |\n"
                "| R1.2 | Reviewer 1 | Clarify cross-validation grouping | Documented patient-level GroupKFold isolation | Section 2.4, p. 9 |\n"
                "| R2.1 | Reviewer 2 | Evaluate runtime scaling beyond 64 samples | Added 256-sample benchmark and memory profile | Section 3.4, Fig. 4 |\n\n"
                "## Point-by-Point Detailed Responses\n\n"
                "### Reviewer 1 — Comment R1.1\n\n"
                "> *\"Point estimates of sensitivity lack uncertainty bounds; please add exact 95% confidence intervals.\"*\n\n"
                "**Author Response:** We agree completely. We computed exact Clopper–Pearson 95% confidence intervals for every recall and precision estimate and updated Table 2 and Section 3.2 accordingly.\n\n"
                "**Revised Excerpt (Section 3.2, p. 11):** *\"Ensemble sensitivity reached 93.6% (95% CI: 91.2%–95.5%) across the held-out validation cohort.\"*\n\n"
                "### Reviewer 2 — Comment R2.1\n\n"
                "> *\"Demonstrate computational scaling on larger cohorts to verify practical clinical deployment.\"*\n\n"
                "**Author Response:** We executed a 256-sample benchmark and added wall-clock runtime and peak RSS memory curves to Section 3.4 (Figure 4), confirming sub-linear memory growth.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.95in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{tabularx}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Point-by-Point Response to Reviewers \\& Schedule of Corrections}\n"
                "\\author{Corresponding Author --- Manuscript MS-2026-0418-R1}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section*{Cover Note to the Editor}\n"
                "Dear Editor and Reviewers, we are grateful for the thorough review. Every comment has been addressed and tracked in Table~\\ref{tab:schedule_corrections}.\n\n"
                "\\section*{Schedule of Corrections}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Master Schedule of Corrections Mapping Reviewer Comments to Manuscript Edits}\n"
                "  \\label{tab:schedule_corrections}\n"
                "  \\begin{tabularx}{\\textwidth}{c l X X l}\n"
                "    \\toprule\n"
                "    ID & Source & Comment Summary & Action Taken & Location \\\\\n"
                "    \\midrule\n"
                "    R1.1 & Reviewer 1 & Add 95\\% CIs for sensitivity & Computed exact Clopper--Pearson 95\\% CIs & Sec.~3.2, Tab.~2 \\\\\n"
                "    R1.2 & Reviewer 1 & Clarify CV patient isolation & Documented patient-level GroupKFold splits & Sec.~2.4, p.~9 \\\\\n"
                "    R2.1 & Reviewer 2 & Verify runtime scaling & Added 256-sample scaling curve and RSS profile & Sec.~3.4, Fig.~4 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n\n"
                "\\section*{Detailed Responses}\n"
                "\\subsection*{Reviewer 1 --- Comment R1.1}\n"
                "\\begin{quote}\\textit{Please report exact 95\\% confidence intervals for all sensitivity metrics.}\\end{quote}\n"
                "\\noindent\\textbf{Response:} Exact Clopper--Pearson 95\\% confidence intervals have been added throughout Section~3.2 and Table~2.\n\n"
                "\\subsection*{Reviewer 2 --- Comment R2.1}\n"
                "\\begin{quote}\\textit{Demonstrate computational scaling on larger clinical cohorts.}\\end{quote}\n"
                "\\noindent\\textbf{Response:} A 256-sample benchmark and peak memory profile are now reported in Section~3.4 (Figure~4).\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Editor Cover Letter", "# Cover Letter to Handling Editor\n\nAppreciation, headline changes, and compliance confirmations.\n"),
                    _doc_node("Schedule of Corrections", "# Schedule of Corrections\n\nMaster audit table linking comment IDs to page/line revisions.\n"),
                    _doc_node("Reviewer 1 & 2 Responses", "# Point-by-Point Responses\n\nVerbatim reviewer quotes paired with revised manuscript excerpts.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Raw Reviewer Decision Letter", "# Decision Letter Archive\n\nUnedited editor and reviewer text for traceability.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="conference_poster_a0",
            name="ISO A0 Scientific Conference Poster",
            category=_CAT_ACADEMIC,
            subcategory="Conference Posters",
            description="Print-ready ISO A0 (841 x 1189 mm) 3-column scientific conference poster with visual hierarchy, QR link slot, high-contrast results table, and key takeaways.",
            tags=["poster", "a0", "conference", "scientific poster", "presentation", "visual", "academic"],
            word_style_profile="presentation",
            markdown=(
                "# Scalable Offline Ensemble Methods for Structural Variant Detection\n\n"
                "**Format:** ISO A0 Portrait (841 × 1,189 mm) | **Viewing Distance Floor:** 1.5 m  \n"
                "**Authors:** Elena Vasquez^1^, Marcus Chen^2^, Amara Okafor^1^  \n"
                "**Affiliations:** ^1^Division of Computational Biology; ^2^Systems Research Institute  \n"
                "**Contact & Repository QR:** `https://example.org/poster-2026` | `e.vasquez@example.edu`\n\n"
                "## Column 1 — Motivation & Objective\n\n"
                "- **Clinical Gap:** Single-algorithm exome copy-number callers exhibit high false-discovery rates on heterogeneous capture kits.\n"
                "- **Objective:** Combine orthogonal read-depth and split-read callers under a calibrated offline ML filter.\n"
                "- **Key Question:** Can probability calibration preserve sensitivity across unseen sequencing cohorts?\n\n"
                "## Column 2 — Pipeline Architecture & Results\n\n"
                "1. **Parallel Calling:** Execute complementary depth and assembly detectors in pinned containers.\n"
                "2. **Consensus Merging:** Collapse redundant breakpoints via 50% reciprocal overlap.\n"
                "3. **Calibrated Scoring:** Rank candidates using group-isolated gradient boosting.\n\n"
                "| Method | Recall (%) | Precision (%) | F1 Score | Median Time (min) |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Best Single Caller | 84.1 | 71.4 | 0.772 | 14.2 |\n"
                "| Uncalibrated Union | 94.8 | 52.3 | 0.674 | 38.6 |\n"
                "| **Calibrated Ensemble** | **93.6** | **90.2** | **0.919** | **21.5** |\n\n"
                "## Column 3 — Key Takeaways & Acknowledgements\n\n"
                "- **+14.7 F1 gain** over the strongest individual caller without external cloud uploads.\n"
                "- **100% air-gapped & reproducible:** Open-source MIT containers and deterministic seeds.\n"
                "- **Funding:** Supported by the Institutional Computational Genomics Fellowship (Grant #2026-09).\n"
            ),
            latex=(
                "\\documentclass[final,25pt,a0paper,portrait]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[a0paper,margin=28mm]{geometry}\n"
                "\\usepackage{multicol}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{hyperref}\n"
                "\\setlength{\\columnsep}{22mm}\n\n"
                "\\begin{document}\n"
                "\\begin{center}\n"
                "  {\\Huge\\bfseries Scalable Offline Ensemble Methods for Structural Variant Detection}\\par\\vspace{12mm}\n"
                "  {\\Large Elena Vasquez\\textsuperscript{1}, Marcus Chen\\textsuperscript{2}, Amara Okafor\\textsuperscript{1}}\\par\\vspace{6mm}\n"
                "  {\\large \\textsuperscript{1}Division of Computational Biology \\quad $|$ \\quad \\textsuperscript{2}Systems Research Institute}\n"
                "\\end{center}\n"
                "\\vspace{10mm}\\hrule\\vspace{12mm}\n\n"
                "\\begin{multicols}{3}\n"
                "\\section*{1. Motivation \\& Objective}\n"
                "Single-caller exome variant detectors suffer high false-discovery rates across heterogeneous capture kits. "
                "We combine complementary callers with a calibrated offline classifier to maximize diagnostic precision.\n\n"
                "\\section*{2. Workflow Architecture}\n"
                "\\begin{enumerate}\n"
                "  \\item Parallel calling in version-pinned containers.\n"
                "  \\item Reciprocal-overlap consensus breakpoint merging.\n"
                "  \\item Group-isolated probability calibration.\n"
                "\\end{enumerate}\n\n"
                "\\section*{3. Primary Benchmark Results}\n"
                "\\begin{center}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Method & Recall & Precision & $F_1$ \\\\\n"
                "    \\midrule\n"
                "    Best Single & 84.1\\% & 71.4\\% & 0.772 \\\\\n"
                "    Union Baseline & 94.8\\% & 52.3\\% & 0.674 \\\\\n"
                "    \\textbf{Ensemble} & \\textbf{93.6\\%} & \\textbf{90.2\\%} & \\textbf{0.919} \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{center}\n\n"
                "\\section*{4. Key Takeaways}\n"
                "\\begin{itemize}\n"
                "  \\item +14.7 $F_1$ improvement over the strongest single caller.\n"
                "  \\item Strictly offline, reproducible, and MIT-licensed.\n"
                "  \\item Code \\& preprint QR: \\texttt{https://example.org/poster-2026}\n"
                "\\end{itemize}\n"
                "\\end{multicols}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Header & Motivation", "# Poster Header & Column 1\n\nTitle banner, authors, clinical gap, and objective bullets.\n"),
                    _doc_node("Methods & Visuals", "# Column 2 — Pipeline & Results\n\nWorkflow schematic, primary benchmark table, and figure captions.\n"),
                    _doc_node("Takeaways & QR Footer", "# Column 3 — Conclusions\n\nThree headline numbers, funding acknowledgements, and QR payload.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Print Preflight Checklist", "# A0 Print Preflight\n\nVerify 841x1189mm trim, >=24pt body font, 300+ DPI vector graphics, and QR scan test.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="lab_report",
            name="Experimental Laboratory Report",
            category=_CAT_ACADEMIC,
            subcategory="Experimental Sciences",
            description="Structured scientific lab report with Objective, Theory & Apparatus, Protocol Steps, Raw Measurements Table, Error Propagation Analysis, and Conclusion.",
            tags=["lab report", "laboratory", "experiment", "error analysis", "physics", "chemistry", "biology", "science"],
            word_style_profile="academic",
            markdown=(
                "# Laboratory Report: Spectrophotometric Kinetics of Enzyme Catalysis\n\n"
                "**Experiment ID:** BIO-304-LAB07  \n"
                "**Investigator:** Daniel Mensah | **Lab Partner:** Sofia Alvarez  \n"
                "**Date Performed:** 12 March 2026 | **Instrument:** UV-Vis Spectrophotometer Model UV-2600\n\n"
                "## 1. Objective & Theoretical Background\n\n"
                "To determine the Michaelis–Menten kinetic constants $K_m$ and $V_{\\max}$ for alkaline phosphatase hydrolyzing $p$-nitrophenyl phosphate at $25.0 \\pm 0.2\\,^{\\circ}\\text{C}$:\n\n"
                "$$\nv_0 = \\frac{V_{\\max} [S]}{K_m + [S]}\n$$\n\n"
                "## 2. Apparatus, Reagents & Safety\n\n"
                "- UV-Vis spectrophotometer (405 nm, 1.00 cm quartz cuvettes, $\\varepsilon = 18,500\\,\\text{M}^{-1}\\text{cm}^{-1}$).\n"
                "- Tris-HCl buffer (pH 8.5, 50 mM), calibrated micropipettes ($\\pm 0.8\\%$), protective eyewear and nitrile gloves.\n\n"
                "## 3. Experimental Measurements\n\n"
                "| Substrate $[S]$ (mM) | Replicate 1 ($\\mu$M/min) | Replicate 2 ($\\mu$M/min) | Mean $v_0 \\pm$ SD ($\\mu$M/min) |\n"
                "| :---: | :---: | :---: | :---: |\n"
                "| 0.10 | 4.18 | 4.32 | 4.25 $\\pm$ 0.10 |\n"
                "| 0.50 | 12.60 | 12.92 | 12.76 $\\pm$ 0.23 |\n"
                "| 2.00 | 21.40 | 21.84 | 21.62 $\\pm$ 0.31 |\n"
                "| 5.00 | 25.10 | 25.44 | 25.27 $\\pm$ 0.24 |\n\n"
                "## 4. Uncertainty & Error Propagation\n\n"
                "Nonlinear least-squares fitting yielded $V_{\\max} = 28.4 \\pm 0.6\\,\\mu\\text{M}\\,\\text{min}^{-1}$ and $K_m = 0.61 \\pm 0.04\\,\\text{mM}$ ($R^2 = 0.998$). "
                "Primary systematic uncertainty arose from cuvette equilibration lag ($\\sim 1.5\\%$) and pipette calibration tolerance.\n\n"
                "## 5. Conclusion\n\n"
                "Measured $K_m$ agrees with the literature reference value ($0.58\\,\\text{mM}$) within one standard error.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Laboratory Report: Spectrophotometric Kinetics of Enzyme Catalysis}\n"
                "\\author{Daniel Mensah \\and Sofia Alvarez}\n"
                "\\date{12 March 2026}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Objective and Theory}\n"
                "We determined the Michaelis--Menten parameters $K_m$ and $V_{\\max}$ according to Equation~\\eqref{eq:mm}:\n"
                "\\begin{equation}\n"
                "v_0 = \\frac{V_{\\max} [S]}{K_m + [S]}\n"
                "\\label{eq:mm}\n"
                "\\end{equation}\n\n"
                "\\section{Apparatus and Protocol}\n"
                "Absorbance at 405~nm was recorded in 1.00~cm quartz cuvettes at $25.0 \\pm 0.2\\,^{\\circ}\\mathrm{C}$ in duplicate.\n\n"
                "\\section{Measurements and Error Analysis}\n"
                "Table~\\ref{tab:lab_kinetics} reports initial reaction velocities across substrate concentrations.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Measured Initial Velocity $v_0$ Across Substrate Concentrations}\n"
                "  \\label{tab:lab_kinetics}\n"
                "  \\begin{tabular}{c c c c}\n"
                "    \\toprule\n"
                "    $[S]$ (mM) & Rep.~1 ($\\mu$M/min) & Rep.~2 ($\\mu$M/min) & Mean $\\pm$ SD \\\\\n"
                "    \\midrule\n"
                "    0.10 & 4.18 & 4.32 & 4.25 $\\pm$ 0.10 \\\\\n"
                "    0.50 & 12.60 & 12.92 & 12.76 $\\pm$ 0.23 \\\\\n"
                "    2.00 & 21.40 & 21.84 & 21.62 $\\pm$ 0.31 \\\\\n"
                "    5.00 & 25.10 & 25.44 & 25.27 $\\pm$ 0.24 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Conclusion}\n"
                "Nonlinear regression yielded $V_{\\max} = 28.4 \\pm 0.6\\,\\mu\\mathrm{M}\\,\\mathrm{min}^{-1}$ and $K_m = 0.61 \\pm 0.04\\,\\mathrm{mM}$ ($R^2 = 0.998$).\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("1. Objective & Theory", "# 1. Objective & Theory\n\nAim, governing equations, and safety precautions.\n"),
                    _doc_node("2. Procedure & Observations", "# 2. Protocol & Measurements\n\nApparatus calibration and raw replicate table.\n"),
                    _doc_node("3. Error Analysis & Conclusion", "# 3. Error Propagation & Conclusion\n\nFit parameters, uncertainty budget, and literature comparison.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Lab Bench Raw Data", "# Raw Bench Notes\n\nSpectrophotometer timestamps and dilution logs.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="ethics_protocol",
            name="Human Research Ethics Protocol",
            category=_CAT_ACADEMIC,
            subcategory="Ethics & Compliance",
            description="HREC / IRB human-subjects research ethics protocol covering Scientific Rationale, Recruitment & Informed Consent, Privacy/POPIA/GDPR Safeguards, Risk-Benefit Matrix, and Data Governance.",
            tags=["ethics", "protocol", "irb", "hrec", "consent", "popia", "gdpr", "clinical governance", "human subjects"],
            word_style_profile="academic",
            markdown=(
                "# Human Research Ethics Committee (HREC / IRB) Study Protocol\n\n"
                "**Protocol Version:** v1.2 (15 March 2026)  \n"
                "**Principal Investigator:** Prof. Amara Okafor  \n"
                "**Institution:** Division of Clinical Research, Meridian University  \n"
                "**Study Type:** Retrospective & Prospective De-Identified Observational Cohort\n\n"
                "## 1. Scientific Rationale & Objectives\n\n"
                "To validate an offline decision-support algorithm for clinical diagnostic triage while enforcing strict statutory privacy protections and participant data sovereignty.\n\n"
                "## 2. Study Population, Eligibility & Recruitment\n\n"
                "- **Inclusion:** Adult participants ($\u2265 18$ years) or paediatric guardians providing written informed consent.\n"
                "- **Exclusion:** Records lacking verified ethics consent provenance.\n"
                "- **Sample Size Justification:** $N = 320$ provides 90% power ($\\alpha = 0.05$) to detect a 6% precision gain.\n\n"
                "## 3. Informed Consent & Right to Withdraw\n\n"
                "Participants receive a plain-language information sheet in their preferred language. Withdrawal may be requested at any time without affecting clinical care.\n\n"
                "## 4. Risk, Benefit & Privacy Safeguards Matrix\n\n"
                "| Governance Domain | Identified Risk | Mitigation & Statutory Control |\n"
                "| :--- | :--- | :--- |\n"
                "| Data Confidentiality | Re-identification of clinical records | Double pseudonymisation; separation of linkage key in encrypted offline vault |\n"
                "| Cross-Border Transfer | Unauthorised cloud export | Strictly local on-premise compute; zero third-party cloud uploads |\n"
                "| Incidental Findings | Actionable clinical discovery | Multidisciplinary clinical review board and genetic counselling referral |\n\n"
                "## 5. Data Retention, Archival & Renewal Schedule\n\n"
                "Pseudonymised research records are retained for 10 years on encrypted institutional storage under role-based access control, subject to annual HREC renewal.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{tabularx}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Human Research Ethics Committee (HREC / IRB) Protocol}\n"
                "\\author{Principal Investigator: Prof. Amara Okafor}\n"
                "\\date{Version 1.2 --- 15 March 2026}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Scientific Rationale and Objectives}\n"
                "This protocol defines governance, informed consent, and privacy safeguards for validating offline clinical diagnostic algorithms.\n\n"
                "\\section{Eligibility and Informed Consent}\n"
                "Written informed consent is obtained in plain language prior to enrolment. Participants retain an unconditional right to withdraw without impacting clinical care.\n\n"
                "\\section{Risk--Benefit and Privacy Governance}\n"
                "Table~\\ref{tab:ethics_safeguards} documents core ethical risks and statutory mitigations.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Ethical Risk Assessment and Data-Sovereignty Mitigations}\n"
                "  \\label{tab:ethics_safeguards}\n"
                "  \\begin{tabularx}{\\textwidth}{l X X}\n"
                "    \\toprule\n"
                "    Domain & Identified Risk & Statutory Control \\\\\n"
                "    \\midrule\n"
                "    Confidentiality & Record re-identification & Double pseudonymisation with isolated offline key \\\\\n"
                "    Data Sovereignty & Unauthorised cloud export & Strictly local institutional compute \\\\\n"
                "    Actionable Findings & Unmanaged clinical disclosure & Multidisciplinary clinical review referral \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n\n"
                "\\section{Retention and Annual Renewal}\n"
                "Encrypted records are archived for 10 years under role-based access control and reviewed annually by the institutional ethics committee.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("1. Protocol Summary & Rationale", "# 1. Study Summary\n\nObjectives, study design, and sample size justification.\n"),
                    _doc_node("2. Consent & Recruitment", "# 2. Informed Consent\n\nParticipant information sheet, consent script, and withdrawal procedure.\n"),
                    _doc_node("3. Privacy & Data Management", "# 3. Data Governance\n\nPseudonymisation architecture, retention schedule, and POPIA/GDPR compliance.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Ethics Submission Checklist", "# HREC / IRB Checklist\n\nPI CVs, institutional permission letters, and renewal calendar.\n"),
                ]),
            ],
        ),

        # ------------------------------------------------------------------
        # Category 2: Technical Writing & Manuals (7 templates)
        # ------------------------------------------------------------------
        DocumentTemplate(
            id="tech_user_manual",
            name="Software User Manual & Admin Guide",
            category=_CAT_TECHNICAL,
            subcategory="Product Documentation",
            description="Multi-chapter software user manual with system requirements, installation steps, core workflows, troubleshooting matrix, and glossary.",
            tags=["manual", "user guide", "documentation", "software", "technical", "admin"],
            word_style_profile="technical",
            markdown=(
                "# Meridian Analytics Suite — User Manual & Administration Guide\n\n"
                "**Version:** 2.4.0  \n"
                "**Document ID:** DOC-UM-240  \n"
                "**Audience:** End Users, Research Analysts, and System Administrators\n\n"
                "# Chapter 1: Getting Started\n\n"
                "## 1.1 Overview\n\n"
                "Meridian Analytics Suite provides offline-first data ingestion, reproducible statistical plotting, and publication-grade document export.\n\n"
                "## 1.2 System Requirements\n\n"
                "| Component | Minimum Specification | Recommended Specification |\n"
                "| :--- | :--- | :--- |\n"
                "| Operating System | Linux x86_64, macOS 13+, Windows 11 | Ubuntu 22.04 LTS / macOS 14+ |\n"
                "| Memory (RAM) | 8 GB | 16 GB or higher |\n"
                "| Disk Space | 2 GB free SSD | 10 GB free NVMe SSD |\n\n"
                "# Chapter 2: Installation and Configuration\n\n"
                "```bash\n"
                "python3 -m venv .venv\n"
                "source .venv/bin/activate\n"
                "pip install meridian-suite==2.4.0\n"
                "meridian --verify-install\n"
                "```\n\n"
                "# Chapter 3: Core Workflows\n\n"
                "1. Create a workspace directory with read/write permissions.\n"
                "2. Import CSV or Parquet datasets using **File -> Import Dataset**.\n"
                "3. Configure visual presets and export deliverables to PDF or DOCX.\n\n"
                "# Chapter 4: Troubleshooting Matrix\n\n"
                "| Symptom | Likely Cause | Resolution |\n"
                "| :--- | :--- | :--- |\n"
                "| `E_LOCK_HELD` on startup | Another active session owns `.workspace.lock` | Close the active session or verify stale PID reclamation |\n"
                "| Missing PDF compiler | Local TeX binaries not in `PATH` | Install TeX Live / MiKTeX or switch to bundled engine |\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{report}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{listings}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Meridian Analytics Suite\\\\\\large User Manual \\& Administration Guide (v2.4.0)}\n"
                "\\author{Technical Documentation Team}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n"
                "\\tableofcontents\n\n"
                "\\chapter{Getting Started}\n"
                "\\section{Overview}\n"
                "Meridian Analytics Suite provides offline-first data ingestion, statistical visualization, and publication-grade document export.\n\n"
                "\\section{System Requirements}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Minimum and Recommended Hardware Requirements}\n"
                "  \\label{tab:sysreq}\n"
                "  \\begin{tabular}{l l l}\n"
                "    \\toprule\n"
                "    Component & Minimum & Recommended \\\\\n"
                "    \\midrule\n"
                "    OS & Linux / macOS 13+ / Win 11 & Ubuntu 22.04 LTS / macOS 14+ \\\\\n"
                "    RAM & 8 GB & 16 GB+ \\\\\n"
                "    Storage & 2 GB SSD & 10 GB NVMe \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\chapter{Installation and Configuration}\n"
                "\\begin{lstlisting}[language=bash]\n"
                "python3 -m venv .venv\n"
                "source .venv/bin/activate\n"
                "pip install meridian-suite==2.4.0\n"
                "meridian --verify-install\n"
                "\\end{lstlisting}\n\n"
                "\\chapter{Core Workflows}\n"
                "\\begin{enumerate}\n"
                "  \\item Initialize a writable project workspace.\n"
                "  \\item Import validated tabular datasets.\n"
                "  \\item Generate figures and compile final deliverables.\n"
                "\\end{enumerate}\n\n"
                "\\chapter{Troubleshooting}\n"
                "Check workspace lockfiles and verify that required export tools are installed in \\texttt{PATH}.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Ch 1 - Getting Started", "# Chapter 1: Getting Started\n\nProduct overview and system requirements.\n"),
                    _doc_node("Ch 2 - Installation", "# Chapter 2: Installation\n\nStep-by-step installation and environment verification.\n"),
                    _doc_node("Ch 3 - Core Workflows", "# Chapter 3: Core Workflows\n\nCommon end-to-end tasks and keyboard shortcuts.\n"),
                    _doc_node("Ch 4 - Troubleshooting & Glossary", "# Chapter 4: Troubleshooting\n\nError codes, recovery steps, and terminology.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Release Notes Draft", "# Release Notes\n\nFeature changelog and migration notices.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="tech_sop",
            name="Standard Operating Procedure (SOP)",
            category=_CAT_TECHNICAL,
            subcategory="Quality & Operations",
            description="ISO-ready Standard Operating Procedure with document control table, roles, step-by-step protocol, QC acceptance gates, and sign-off block.",
            tags=["sop", "protocol", "iso", "quality", "operations", "compliance", "laboratory"],
            word_style_profile="technical",
            markdown=(
                "# Standard Operating Procedure: Automated Data Integrity Verification\n\n"
                "| Field | Value |\n"
                "| :--- | :--- |\n"
                "| **SOP Identifier** | SOP-OPS-014 |\n"
                "| **Version** | 3.1 |\n"
                "| **Effective Date** | 2026-01-15 |\n"
                "| **Review Cycle** | Annual (12 months) |\n"
                "| **Process Owner** | Quality Assurance Lead |\n\n"
                "## 1. Purpose\n\n"
                "Establish a repeatable, auditable procedure for validating SHA-256 checksums and schema conformance on incoming analytical datasets prior to downstream processing.\n\n"
                "## 2. Scope\n\n"
                "Applies to all production batch ingests processed by Operations Engineering and Bioinformatics Support teams.\n\n"
                "## 3. Roles and Responsibilities\n\n"
                "- **Operator:** Executes intake verification and logs checksum manifests.\n"
                "- **Quality Reviewer:** Audits exception tickets and signs off on quarantine releases.\n\n"
                "## 4. Step-by-Step Procedure\n\n"
                "1. **Stage Payload:** Copy incoming archive into the isolated read-only staging directory.\n"
                "2. **Verify Manifest:** Compute SHA-256 hashes and compare against `SHA256SUMS.txt`.\n"
                "3. **Schema Check:** Run automated column-type and null-rate validator.\n"
                "4. **Promote or Quarantine:** Move passing batches to production; move failures to `quarantine/` and file an incident record.\n\n"
                "## 5. Quality Control Acceptance Criteria\n\n"
                "| Gate | Metric | Pass Threshold | Escalation Action |\n"
                "| :--- | :--- | :---: | :--- |\n"
                "| QC-1 | SHA-256 Digest Match | 100% of files | Reject batch immediately |\n"
                "| QC-2 | Missing Key Fields | 0% | Hold in quarantine and notify supplier |\n\n"
                "## 6. Revision History and Sign-Off\n\n"
                "| Version | Date | Author | Summary of Change |\n"
                "| :---: | :---: | :--- | :--- |\n"
                "| 3.0 | 2025-01-10 | R. Patel | Initial automated checksum workflow |\n"
                "| 3.1 | 2026-01-15 | E. Vasquez | Added schema null-rate gate QC-2 |\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.9in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Standard Operating Procedure (SOP-OPS-014)\\\\\\large Automated Data Integrity Verification}\n"
                "\\author{Quality Assurance Operations}\n"
                "\\date{Effective: 2026-01-15 \\quad | \\quad Version 3.1}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Document Control Metadata}\n"
                "  \\begin{tabular}{l l}\n"
                "    \\toprule\n"
                "    Field & Value \\\\\n"
                "    \\midrule\n"
                "    SOP Identifier & SOP-OPS-014 \\\\\n"
                "    Version & 3.1 \\\\\n"
                "    Review Cycle & Annual \\\\\n"
                "    Owner & Quality Assurance Lead \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Purpose and Scope}\n"
                "Establish an auditable procedure for validating SHA-256 checksums and schema conformance on incoming analytical datasets.\n\n"
                "\\section{Step-by-Step Procedure}\n"
                "\\begin{enumerate}\n"
                "  \\item Stage incoming payload into the isolated read-only staging path.\n"
                "  \\item Verify SHA-256 digests against \\texttt{SHA256SUMS.txt}.\n"
                "  \\item Execute automated schema and completeness validation.\n"
                "  \\item Promote verified payloads or isolate failures in \\texttt{quarantine/}.\n"
                "\\end{enumerate}\n\n"
                "\\section{Quality Control Gates}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{QC Acceptance Criteria}\n"
                "  \\begin{tabular}{l l c l}\n"
                "    \\toprule\n"
                "    Gate & Metric & Pass Threshold & Escalation \\\\\n"
                "    \\midrule\n"
                "    QC-1 & SHA-256 Match & 100\\% & Reject batch \\\\\n"
                "    QC-2 & Missing Keys & 0\\% & Quarantine \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Approval Sign-Off}\n"
                "Prepared by: \\underline{\\hspace{4cm}} \\hfill Approved by: \\underline{\\hspace{4cm}}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Document Control & Purpose", "# Document Control\n\nSOP metadata, purpose, scope, and definitions.\n"),
                    _doc_node("Procedure & Safety", "# Procedure\n\nNumbered operational steps and safety checks.\n"),
                    _doc_node("QC Gates & Revision Log", "# Quality Control\n\nAcceptance thresholds, deviations, and sign-off table.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Regulatory References", "# Regulatory References\n\nApplicable ISO/IEC or institutional governance clauses.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="tech_api_reference",
            name="API / SDK Technical Reference Manual",
            category=_CAT_TECHNICAL,
            subcategory="Developer Documentation",
            description="REST API & SDK reference guide with authentication, endpoint specification table, JSON payloads, and error-code matrix.",
            tags=["api", "sdk", "rest", "reference", "developer", "json", "endpoints"],
            word_style_profile="technical",
            markdown=(
                "# Horizon Core REST API & Python SDK Reference (v2)\n\n"
                "**Base URL:** `https://api.example.org/v2`  \n"
                "**Authentication:** Bearer Token (`Authorization: Bearer <API_TOKEN>`)  \n"
                "**Content-Type:** `application/json; charset=utf-8`\n\n"
                "## 1. Authentication & Rate Limits\n\n"
                "All endpoints require TLS 1.3 and a scoped bearer token. Standard tenants receive 600 requests/minute with burst headers (`X-RateLimit-Remaining`).\n\n"
                "## 2. Endpoint Summary\n\n"
                "| Method | Endpoint | Scope | Description |\n"
                "| :---: | :--- | :--- | :--- |\n"
                "| `GET` | `/projects` | `projects:read` | List paginated project workspaces |\n"
                "| `POST` | `/projects/{id}/jobs` | `jobs:write` | Submit an asynchronous analysis job |\n"
                "| `GET` | `/jobs/{job_id}` | `jobs:read` | Retrieve job status and artifact manifest |\n\n"
                "## 3. Submit Analysis Job (`POST /projects/{id}/jobs`)\n\n"
                "### Request Payload\n\n"
                "```json\n"
                "{\n"
                "  \"pipeline\": \"consensus-v2\",\n"
                "  \"profile\": \"balanced\",\n"
                "  \"dry_run\": false\n"
                "}\n"
                "```\n\n"
                "### Response (`202 Accepted`)\n\n"
                "```json\n"
                "{\n"
                "  \"job_id\": \"job_9f42c1a0\",\n"
                "  \"status\": \"queued\",\n"
                "  \"created_at\": \"2026-03-14T09:12:00Z\"\n"
                "}\n"
                "```\n\n"
                "## 4. Error Status Matrix\n\n"
                "| HTTP Status | Error Code | Recommended Client Action |\n"
                "| :---: | :--- | :--- |\n"
                "| `400` | `INVALID_SCHEMA` | Inspect `details[]` and fix request payload |\n"
                "| `401` | `AUTH_EXPIRED` | Refresh bearer token and retry |\n"
                "| `429` | `RATE_LIMITED` | Back off exponentially using `Retry-After` header |\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.95in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{listings}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Horizon Core REST API \\& SDK Reference (v2)}\n"
                "\\author{Platform Engineering Team}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Authentication and Rate Limits}\n"
                "Requests target \\texttt{https://api.example.org/v2} over TLS 1.3 with \\texttt{Authorization: Bearer <TOKEN>}. Rate limits default to 600 requests/minute.\n\n"
                "\\section{Endpoint Summary}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Core v2 REST Endpoints}\n"
                "  \\begin{tabular}{l l l}\n"
                "    \\toprule\n"
                "    Method & Path & Description \\\\\n"
                "    \\midrule\n"
                "    \\texttt{GET} & \\texttt{/projects} & List project workspaces \\\\\n"
                "    \\texttt{POST} & \\texttt{/projects/\\{id\\}/jobs} & Submit analysis job \\\\\n"
                "    \\texttt{GET} & \\texttt{/jobs/\\{job\\_id\\}} & Query job status \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Example Request}\n"
                "\\begin{lstlisting}\n"
                "{\n"
                "  \"pipeline\": \"consensus-v2\",\n"
                "  \"profile\": \"balanced\",\n"
                "  \"dry_run\": false\n"
                "}\n"
                "\\end{lstlisting}\n\n"
                "\\section{Error Codes}\n"
                "Clients must handle HTTP 400 (\\texttt{INVALID\\_SCHEMA}), 401 (\\texttt{AUTH\\_EXPIRED}), and 429 (\\texttt{RATE\\_LIMITED}).\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Overview & Auth", "# Overview & Authentication\n\nBase URLs, bearer scopes, and rate limiting.\n"),
                    _doc_node("Endpoints Reference", "# Endpoints Reference\n\nResource routes, schemas, and sample payloads.\n"),
                    _doc_node("SDK & Error Handling", "# SDK Examples & Errors\n\nClient snippets, retries, and status code matrix.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("OpenAPI Schema Notes", "# Schema Evolution\n\nBreaking-change policy and deprecation schedule.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="tech_rfc_adr",
            name="Architecture RFC & Decision Record (ADR)",
            category=_CAT_TECHNICAL,
            subcategory="Systems Architecture",
            description="Engineering Request for Comments / Architecture Decision Record with decision drivers, option trade-off matrix, security review, and rollback plan.",
            tags=["rfc", "adr", "architecture", "engineering", "design doc", "decision record"],
            word_style_profile="technical",
            markdown=(
                "# RFC-042 / ADR-019: Content-Addressed Atomic Snapshot Storage\n\n"
                "| Metadata | Value |\n"
                "| :--- | :--- |\n"
                "| **Document ID** | RFC-042 / ADR-019 |\n"
                "| **Status** | Proposed -> Accepted |\n"
                "| **Authors** | Marcus Chen, Priya Nair |\n"
                "| **Target Release** | v3.0 |\n\n"
                "## 1. Context and Problem Statement\n\n"
                "Frequent autosave events write redundant full-document copies, inflating project backup archives and risking partial writes during sudden power loss.\n\n"
                "## 2. Decision Drivers\n\n"
                "- Zero data loss under abrupt process termination (`fsync` + atomic rename).\n"
                "- Deduplicated storage footprint across repeated manual and automatic snapshots.\n"
                "- Verifiable SHA-256 integrity prior to any restore operation.\n\n"
                "## 3. Considered Options\n\n"
                "| Option | Crash Safety | Storage Overhead | Implementation Complexity |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Option A: In-Place Overwrite | Low | Minimal | Low |\n"
                "| Option B: SQLite BLOB Store | High | Moderate | Medium |\n"
                "| Option C: Atomic Flat Files + SHA-256 Index | High | Low (deduplicated) | Low-Medium |\n\n"
                "## 4. Decision Outcome\n\n"
                "Adopt **Option C (Atomic Flat Files + SHA-256 Index)** so individual documents remain human-inspectable and Git-friendly while guaranteeing atomic persistence.\n\n"
                "## 5. Security, Privacy, and Rollback Plan\n\n"
                "- All snapshot identifiers are sanitized against path traversal before disk I/O.\n"
                "- Rollback path retains backward read compatibility for legacy unhashed snapshots.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{RFC-042 / ADR-019: Content-Addressed Atomic Snapshot Storage}\n"
                "\\author{Marcus Chen \\and Priya Nair}\n"
                "\\date{Status: Accepted \\quad | \\quad Target: v3.0}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Context and Problem Statement}\n"
                "Frequent autosave events write redundant full copies, inflating backup footprints and risking partial writes during crashes.\n\n"
                "\\section{Decision Drivers}\n"
                "\\begin{itemize}\n"
                "  \\item Atomic crash-safe persistence via temporary files, \\texttt{fsync}, and rename.\n"
                "  \\item Content deduplication using SHA-256 digests.\n"
                "  \\item Fail-closed integrity checks prior to snapshot restoration.\n"
                "\\end{itemize}\n\n"
                "\\section{Considered Options}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Architectural Trade-Off Comparison}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Option & Crash Safety & Storage & Complexity \\\\\n"
                "    \\midrule\n"
                "    A: In-Place Overwrite & Low & Minimal & Low \\\\\n"
                "    B: SQLite BLOB Store & High & Moderate & Medium \\\\\n"
                "    C: Atomic Files + SHA-256 & High & Low & Low-Medium \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Decision Outcome and Rollback}\n"
                "We select Option C to preserve transparent file inspection alongside atomic reliability. Legacy readers remain supported throughout v3.x.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Context & Drivers", "# Context & Decision Drivers\n\nProblem framing, constraints, and non-goals.\n"),
                    _doc_node("Options & Decision", "# Considered Options\n\nTrade-off matrix and chosen architecture.\n"),
                    _doc_node("Security & Rollback", "# Security & Rollback\n\nThreat model, migration steps, and fallback plan.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Review Comments", "# Design Review Feedback\n\nStakeholder questions and sign-offs.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="tech_whitepaper",
            name="Engineering & Technical Whitepaper",
            category=_CAT_TECHNICAL,
            subcategory="Thought Leadership",
            description="Authoritative technical whitepaper with Executive Summary, Architecture Blueprint, Quantitative ROI/Benchmarks, and Deployment Roadmap.",
            tags=["whitepaper", "technical", "engineering", "architecture", "benchmarks", "enterprise"],
            word_style_profile="technical",
            markdown=(
                "# Zero-Trust Offline Computing for Regulated Scientific Workspaces\n\n"
                "**Publication Type:** Technical Whitepaper  \n"
                "**Prepared by:** Systems Architecture Group  \n"
                "**Date:** 2026\n\n"
                "## Executive Summary\n\n"
                "Organizations handling clinical genomics, intellectual property, and proprietary telemetry face mounting compliance risks when relying on cloud-only authoring tools. "
                "This whitepaper details an air-gap-first architecture that delivers real-time multi-format publishing, local AI assistance, and cryptographic auditability without external data egress.\n\n"
                "## 1. Industry Challenge\n\n"
                "Cross-border data protection regulations prohibit unconsented transfer of sensitive participant records to third-party SaaS endpoints.\n\n"
                "## 2. Reference Architecture\n\n"
                "1. **Default-Deny Network Policy:** Outbound HTTP/S sockets are blocked unless explicitly authorized per session.\n"
                "2. **Local Deterministic Compilers:** Native PDF and OpenXML engines run offline with pinned checksums.\n"
                "3. **Tamper-Evident Backups:** Every archive ships with a SHA-256 file manifest.\n\n"
                "## 3. Operational Impact Benchmarks\n\n"
                "| Operational Metric | Cloud SaaS Workflow | Air-Gap Local Architecture |\n"
                "| :--- | :---: | :---: |\n"
                "| External Data Egress | Continuous | 0 Bytes (Verified) |\n"
                "| Mean Document Compile Latency | 4.8 s (network dependent) | 1.1 s (local NVMe) |\n"
                "| Audit Reproducibility | Variable | 100% Deterministic |\n\n"
                "## 4. Phased Deployment Roadmap\n\n"
                "- **Phase 1 (Weeks 1-4):** Pilot deployment on isolated workstation group.\n"
                "- **Phase 2 (Weeks 5-8):** Security sign-off, backup drill, and user onboarding.\n"
                "- **Phase 3 (Weeks 9-12):** Organization-wide rollout with automated integrity checks.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Zero-Trust Offline Computing for Regulated Scientific Workspaces\\\\\\large Technical Whitepaper}\n"
                "\\author{Systems Architecture Group}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "This whitepaper presents an air-gap-first engineering architecture for regulated research environments, enabling local multi-format publishing and cryptographic auditability with zero external data egress.\n"
                "\\end{abstract}\n\n"
                "\\section{Industry Challenge}\n"
                "Data protection frameworks strictly constrain unconsented transmission of clinical and proprietary records to third-party cloud platforms.\n\n"
                "\\section{Reference Architecture}\n"
                "\\begin{enumerate}\n"
                "  \\item Default-deny outbound network policy with explicit operator override.\n"
                "  \\item Offline deterministic document compilation and statistical visualization.\n"
                "  \\item SHA-256 manifest verification across every backup archive.\n"
                "\\end{enumerate}\n\n"
                "\\section{Operational Benchmarks}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Cloud SaaS vs. Air-Gap Local Architecture}\n"
                "  \\begin{tabular}{l c c}\n"
                "    \\toprule\n"
                "    Metric & Cloud SaaS & Air-Gap Local \\\\\n"
                "    \\midrule\n"
                "    External Egress & Continuous & 0 Bytes \\\\\n"
                "    Compile Latency & 4.8 s & 1.1 s \\\\\n"
                "    Reproducibility & Variable & 100\\% Deterministic \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Deployment Roadmap}\n"
                "A 12-week phased adoption plan covers pilot validation, compliance audit, and full deployment.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Executive Summary", "# Executive Summary\n\nHigh-level business and engineering takeaway.\n"),
                    _doc_node("Challenge & Architecture", "# Architecture\n\nProblem space and technical design pillars.\n"),
                    _doc_node("Benchmarks & Roadmap", "# Benchmarks & Roadmap\n\nMeasured outcomes and adoption timeline.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Compliance References", "# Compliance Notes\n\nSecurity standards and threat-model citations.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="security_audit_report",
            name="Application Security & Privacy Audit Report",
            category=_CAT_TECHNICAL,
            subcategory="Security & Compliance",
            description="Structured vulnerability, threat-model, and privacy audit report with Executive Risk Rating, CVSS Findings Matrix, Proof-of-Verification, and Remediation SLA Tracker.",
            tags=["security", "audit", "vulnerability", "privacy", "threat model", "cvss", "compliance", "pentest"],
            word_style_profile="technical",
            markdown=(
                "# Application Security & Privacy Audit Report\n\n"
                "**Target System:** Meridian Local Publishing Engine v2.4  \n"
                "**Audit Window:** 02–14 March 2026 | **Classification:** Confidential — Internal Engineering  \n"
                "**Assessment Scope:** Static AST Analysis, Path-Jail Fuzzing, Cryptographic Vault Review, Air-Gap Verification\n\n"
                "## 1. Executive Summary & Overall Posture\n\n"
                "Across 18 security controls evaluated, **0 Critical** and **0 High** vulnerabilities remain open. "
                "Two Medium findings were remediated and re-verified prior to release sign-off; two Low hardening recommendations are scheduled for v2.5.\n\n"
                "## 2. Findings & Remediation Matrix\n\n"
                "| Finding ID | Severity | Component | Summary | Status | SLA |\n"
                "| :---: | :---: | :--- | :--- | :---: | :---: |\n"
                "| SEC-01 | Medium | Archive Importer | Enforce symlink refusal inside zip extraction | Verified Fixed | Closed |\n"
                "| SEC-02 | Medium | Custom Skill Loader | Cap YAML frontmatter bytes and strip control chars | Verified Fixed | Closed |\n"
                "| SEC-03 | Low | Export Diagnostics | Redact full workstation paths in diagnostic logs | Open | v2.5 |\n"
                "| SEC-04 | Low | Password Vault | Display entropy meter on vault passphrase creation | Open | v2.5 |\n\n"
                "## 3. Privacy & Zero-Telemetry Verification\n\n"
                "- **Network Isolation:** Loopback-only (`127.0.0.1`) policy verified under packet-capture simulation; zero outbound DNS/HTTP calls.\n"
                "- **Dynamic Execution Gate:** Zero `eval()`/`exec()` calls and zero silent exception swallowing confirmed via AST scan.\n\n"
                "## 4. Sign-Off\n\n"
                "Release candidate `v2.4.0-rc3` meets institutional security and air-gapped privacy gates.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.95in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{tabularx}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Application Security \\& Privacy Audit Report}\n"
                "\\author{Security Engineering Review Team}\n"
                "\\date{15 March 2026}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Executive Summary}\n"
                "Eighteen security and privacy controls were audited across static AST hygiene, archive path-jailing, cryptographic vaulting, and network air-gap enforcement. "
                "Zero Critical or High vulnerabilities remain open.\n\n"
                "\\section{Findings and Remediation Tracker}\n"
                "Table~\\ref{tab:sec_findings} summarizes all identified findings and verification states.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Security Audit Findings and Remediation Verification Status}\n"
                "  \\label{tab:sec_findings}\n"
                "  \\begin{tabularx}{\\textwidth}{c c l X c}\n"
                "    \\toprule\n"
                "    ID & Severity & Component & Summary & Status \\\\\n"
                "    \\midrule\n"
                "    SEC-01 & Medium & Archive Importer & Refuse symlink escape during extraction & Fixed \\\\\n"
                "    SEC-02 & Medium & Skill Loader & Cap frontmatter bytes and sanitize controls & Fixed \\\\\n"
                "    SEC-03 & Low & Diagnostics & Redact local workstation paths in logs & Scheduled \\\\\n"
                "    SEC-04 & Low & Cipher Vault & Add passphrase strength meter & Scheduled \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n\n"
                "\\section{Privacy and Release Sign-Off}\n"
                "Loopback-only operation and zero outbound telemetry were confirmed. The release candidate satisfies all mandatory security gates.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Executive Risk Summary", "# Executive Summary\n\nScope, risk posture, and release sign-off verdict.\n"),
                    _doc_node("Findings & CVSS Matrix", "# Findings Matrix\n\nDetailed vulnerabilities, reproduction steps, and patch verification.\n"),
                    _doc_node("Privacy & Air-Gap Audit", "# Privacy & Telemetry Verification\n\nNetwork isolation, cryptographic review, and AST hygiene report.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Threat Model & Evidence", "# Threat Model Notes\n\nAttack surfaces, fuzzing corpora, and SHA-256 build digests.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="release_notes",
            name="Software Release Notes & Changelog",
            category=_CAT_TECHNICAL,
            subcategory="Release Engineering",
            description="Semantic-versioned software release notes and Keep-a-Changelog pack with Highlights, Breaking Changes, Migration Steps, Checksums, and Known Issues.",
            tags=["release notes", "changelog", "semver", "software release", "migration", "checksums", "engineering"],
            word_style_profile="technical",
            markdown=(
                "# Release Notes — Meridian Studio v2.4.0\n\n"
                "**Release Date:** 2026-03-20 | **Channel:** Stable (MIT License)  \n"
                "**Compatibility:** Python 3.9–3.13 | Linux, macOS, Windows (Rootless Portable)\n\n"
                "## Highlights\n\n"
                "- **BlueprintShelf 50-Template Catalog:** Added systematic review, A0 poster, ethics protocol, story bible, and billing templates.\n"
                "- **ScribeMind 65-Skill Auto-Router:** Added five domain-specialist document coaches running strictly offline.\n"
                "- **Zero-Loss Recovery:** Strengthened WAL journaling and atomic snapshot writes.\n\n"
                "## Detailed Changelog\n\n"
                "### Added\n"
                "- Unified offline CSL 1.0.2 formatter supporting six built-in citation styles and custom `.csl` files.\n"
                "- Streaming SQLite pagination for multi-million-row benchmark tables.\n\n"
                "### Changed\n"
                "- Reduced startup memory footprint by 28% via lazy module hydration.\n\n"
                "### Fixed\n"
                "- Preserved portrait/landscape section markers across round-trip OOXML exports.\n\n"
                "## Upgrade & Migration Checklist\n\n"
                "1. Back up active project folders before upgrading.\n"
                "2. Verify installer SHA-256 checksums below.\n"
                "3. Run `HealthBeacon -> Verify Project Health` after opening existing workspaces.\n\n"
                "| Artifact | Platform | SHA-256 Prefix |\n"
                "| :--- | :--- | :--- |\n"
                "| `meridian-2.4.0-linux.tar.gz` | Linux x86_64 | `a84f91c2e7b0...` |\n"
                "| `meridian-2.4.0-macos.dmg` | macOS Universal | `d31b04f89a12...` |\n"
                "| `meridian-2.4.0-win64.exe` | Windows 11 x64 | `7c92e5a14d88...` |\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.95in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Release Notes --- Meridian Studio v2.4.0}\n"
                "\\author{Release Engineering Team}\n"
                "\\date{2026-03-20}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Release Highlights}\n"
                "\\begin{itemize}\n"
                "  \\item Expanded BlueprintShelf template library to 50 cross-editor templates.\n"
                "  \\item Expanded ScribeMind offline auto-routed assistant to 65 specialist skills.\n"
                "  \\item Lowered startup memory usage by 28\\% via lazy module initialization.\n"
                "\\end{itemize}\n\n"
                "\\section{Upgrade Steps}\n"
                "\\begin{enumerate}\n"
                "  \\item Back up existing project bundles prior to upgrading.\n"
                "  \\item Verify release SHA-256 digests against Table~\\ref{tab:release_hashes}.\n"
                "  \\item Run the HealthBeacon health verification after launch.\n"
                "\\end{enumerate}\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Signed Release Artifact Checksums}\n"
                "  \\label{tab:release_hashes}\n"
                "  \\begin{tabular}{l l l}\n"
                "    \\toprule\n"
                "    Artifact & Platform & SHA-256 Prefix \\\\\n"
                "    \\midrule\n"
                "    \\texttt{meridian-2.4.0-linux.tar.gz} & Linux x86\\_64 & \\texttt{a84f91c2e7b0...} \\\\\n"
                "    \\texttt{meridian-2.4.0-macos.dmg} & macOS Universal & \\texttt{d31b04f89a12...} \\\\\n"
                "    \\texttt{meridian-2.4.0-win64.exe} & Windows 11 x64 & \\texttt{7c92e5a14d88...} \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Highlights & Changelog", "# Release Notes v2.4.0\n\nHeadline features, Added/Changed/Fixed lists, and breaking notices.\n"),
                    _doc_node("Migration & Checksums", "# Upgrade Guide\n\nMigration steps, SHA-256 digests, and known issues.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Commit & PR Digest", "# Merged PR Log\n\nRaw engineering tickets grouped for release categorization.\n"),
                ]),
            ],
        ),

        # ------------------------------------------------------------------
        # Category 3: Fiction & Screenwriting (9 templates)
        # ------------------------------------------------------------------
        DocumentTemplate(
            id="fiction_novel",
            name="Novel Manuscript (Chapters & Scenes)",
            category=_CAT_FICTION,
            subcategory="Long-Form Fiction",
            description="Three-act novel manuscript with chapter/scene hierarchy, standard manuscript LaTeX typesetting, character dossiers, and world-building bible.",
            tags=["novel", "fiction", "chapters", "scenes", "story", "book", "manuscript"],
            word_style_profile="manuscript",
            markdown=(
                "# The Glass Meridian\n\n"
                "**Author:** Jordan Rivera  \n"
                "**Genre:** Speculative Literary Fiction  \n"
                "**Target Word Count:** 85,000 words\n\n"
                "# Part I: The Quiet Cartographer\n\n"
                "## Chapter 1: Salt and Brass\n\n"
                "### Scene 1: The Harbor Observatory\n\n"
                "Rain drummed steadily against the tall leaded windows of the harbor observatory as Clara aligned the brass sextant over the tide ledger. "
                "Three nights in a row, the coastal beacon had blinked four seconds out of phase with the naval almanac.\n\n"
                "\"You are staring at a burnt-out relay,\" Mateo said from the stairwell, shaking water from his oilskin coat.\n\n"
                "\"Relays drift randomly,\" Clara answered without lifting her gaze from the ink-stained margin. \"This one is counting down.\"\n\n"
                "### Scene 2: The Locked Drawer\n\n"
                "Beneath the cedar chart table rested an uncatalogued logbook bound in faded canvas, its clasp freshly pried open.\n\n"
                "## Chapter 2: Low Tide\n\n"
                "By dawn the mist had retreated past the breakwater, exposing stones that had not surfaced since the winter of ninety-four.\n"
            ),
            latex=(
                "\\documentclass[12pt,a4paper,oneside]{book}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1.1in]{geometry}\n"
                "\\usepackage{setspace}\n"
                "\\doublespacing\n\n"
                "\\title{The Glass Meridian}\n"
                "\\author{Jordan Rivera}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\frontmatter\n"
                "\\maketitle\n"
                "\\mainmatter\n\n"
                "\\part{The Quiet Cartographer}\n\n"
                "\\chapter{Salt and Brass}\n"
                "Rain drummed steadily against the tall leaded windows of the harbor observatory as Clara aligned the brass sextant over the tide ledger. "
                "Three nights in a row, the coastal beacon had blinked four seconds out of phase with the naval almanac.\n\n"
                "``You are staring at a burnt-out relay,'' Mateo said from the stairwell, shaking water from his coat.\n\n"
                "``Relays drift randomly,'' Clara answered. ``This one is counting down.''\n\n"
                "\\chapter{Low Tide}\n"
                "By dawn the mist had retreated past the breakwater, exposing stones that had not surfaced in thirty years.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _folder_node("Part I - Act One", [
                        _doc_node("Chapter 1 - Scene 1: The Observatory", "# Chapter 1: Salt and Brass\n\nRain drummed against the observatory windows as Clara inspected the tide ledger.\n"),
                        _doc_node("Chapter 1 - Scene 2: The Locked Drawer", "# Scene 2: The Locked Drawer\n\nBeneath the chart table rested an uncatalogued logbook.\n"),
                        _doc_node("Chapter 2 - Low Tide", "# Chapter 2: Low Tide\n\nBy dawn the mist retreated past the breakwater.\n"),
                    ]),
                    _folder_node("Part II - Act Two", [
                        _doc_node("Chapter 3 - Crossing", "# Chapter 3: Crossing\n\nEscalating stakes and midpoint reversal.\n"),
                    ]),
                ]),
                _folder_node("Characters & World", [
                    _doc_node("Character Dossier - Clara", "# Clara\n\n- **Role:** Cartographer\n- **Goal:** Decode the beacon anomaly\n- **Flaw:** Distrusts official channels\n"),
                    _doc_node("Setting - Harbor Observatory", "# Harbor Observatory\n\nLimestone tower overlooking the northern shoals.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Plot Outline & Timeline", "# Plot Outline\n\nAct I inciting incident, Act II midpoint, Act III climax.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="fiction_short_story",
            name="Literary Short Story Manuscript",
            category=_CAT_FICTION,
            subcategory="Short Fiction",
            description="Standard Shunn-style short story submission format with contact header, word count line, clean scene breaks, and closing mark.",
            tags=["short story", "fiction", "literary", "submission", "shunn", "creative writing"],
            word_style_profile="manuscript",
            markdown=(
                "**Author:** Jordan Rivera | contact@example.com  \n"
                "**Approximate Word Count:** 3,200 words\n\n"
                "# The Last Clockmaker of Station Nine\n\n"
                "*by Jordan Rivera*\n\n"
                "Every Tuesday at seven past noon, the brass pendulum in the concourse stalled for a single heartbeat, and no commuter looked up from their ticket stub to notice. "
                "Only Miriam, perched behind the narrow glass counter of the repair kiosk, heard the catch in the escapement.\n\n"
                "She laid her jeweler's loupe beside a porcelain saucer of tiny screws. Today the pause lasted two full seconds.\n\n"
                "***\n\n"
                "When the stationmaster finally unlocked the service ladder, the clock tower smelled of warm machine oil and dry cedar. "
                "Tucked neatly behind the bronze counterweight sat a folded timetable dated forty years ahead.\n\n"
                "**#**\n"
            ),
            latex=(
                "\\documentclass[12pt,letterpaper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{setspace}\n"
                "\\doublespacing\n\n"
                "\\begin{document}\n"
                "\\noindent Jordan Rivera \\hfill About 3,200 words\\\\\n"
                "contact@example.com\n\n"
                "\\vspace{2cm}\n"
                "\\begin{center}\n"
                "  {\\Large\\bfseries The Last Clockmaker of Station Nine}\\\\[0.5em]\n"
                "  by Jordan Rivera\n"
                "\\end{center}\n"
                "\\vspace{1cm}\n\n"
                "Every Tuesday at seven past noon, the brass pendulum in the concourse stalled for a single heartbeat, and no commuter looked up from their ticket stub to notice. "
                "Only Miriam, perched behind the narrow glass counter of the repair kiosk, heard the catch in the escapement.\n\n"
                "\\begin{center} * * * \\end{center}\n\n"
                "When the stationmaster finally unlocked the service ladder, the clock tower smelled of warm machine oil and dry cedar.\n\n"
                "\\begin{center} \\# \\end{center}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Opening & Inciting Moment", "# Opening\n\nEstablish setting, character voice, and quiet disruption.\n"),
                    _doc_node("Turning Point & Resolution", "# Turning Point\n\nEscalate tension to the decisive revelation.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Submission Markets", "# Submission Log\n\nTarget literary journals and word limits.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="fiction_novella",
            name="Novella Manuscript",
            category=_CAT_FICTION,
            subcategory="Mid-Length Fiction",
            description="Focused five-chapter novella structure (20,000–40,000 words) built around a tight single-POV narrative arc.",
            tags=["novella", "fiction", "chapters", "manuscript", "creative writing"],
            word_style_profile="manuscript",
            markdown=(
                "# Winter at the Salt Flats\n\n"
                "**Author:** Jordan Rivera  \n"
                "**Format:** Novella (Target: 28,000 words)\n\n"
                "# Chapter 1: Arrival\n\n"
                "The freight train slowed where the iron tracks disappeared under a crust of pale alkali dust. "
                "Elias lifted his canvas satchel from the rack and stepped onto a platform that looked out over forty miles of white horizon.\n\n"
                "# Chapter 2: The Survey Camp\n\n"
                "Six corrugated huts stood anchored with steel cables against the afternoon crosswind. "
                "Inside the drafting shed, someone had pinned red twine across the geological survey map in concentric rings.\n\n"
                "# Chapter 3: The Tremor\n\n"
                "At midnight the lantern hooks swung in unison without a whisper of wind outside.\n\n"
                "# Chapter 4: Reckoning\n\n"
                "Elias carried the seismograph strip across the frozen flats toward the northern ridge.\n\n"
                "# Chapter 5: Thaw\n\n"
                "When the spring supply convoy arrived, only the stone cairn remained to mark where the camp had stood.\n"
            ),
            latex=(
                "\\documentclass[12pt,a4paper,oneside]{report}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1.1in]{geometry}\n"
                "\\usepackage{setspace}\n"
                "\\onehalfspacing\n\n"
                "\\title{Winter at the Salt Flats\\\\\\large A Novella}\n"
                "\\author{Jordan Rivera}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\chapter{Arrival}\n"
                "The freight train slowed where the iron tracks disappeared under a crust of pale alkali dust. "
                "Elias stepped onto a platform overlooking forty miles of white horizon.\n\n"
                "\\chapter{The Survey Camp}\n"
                "Six corrugated huts stood anchored with steel cables against the afternoon crosswind.\n\n"
                "\\chapter{The Tremor}\n"
                "At midnight the lantern hooks swung in unison without a whisper of wind outside.\n\n"
                "\\chapter{Reckoning}\n"
                "Elias carried the seismograph strip across the frozen flats toward the northern ridge.\n\n"
                "\\chapter{Thaw}\n"
                "When the spring supply convoy arrived, only the stone cairn remained.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Chapter 1 - Arrival", "# Chapter 1: Arrival\n\nIntroduce the protagonist and isolated setting.\n"),
                    _doc_node("Chapter 2 - The Survey Camp", "# Chapter 2: The Survey Camp\n\nDeepen mystery and interpersonal friction.\n"),
                    _doc_node("Chapter 3 - The Tremor", "# Chapter 3: The Tremor\n\nMidpoint crisis that locks the protagonist in place.\n"),
                    _doc_node("Chapter 4 - Reckoning", "# Chapter 4: Reckoning\n\nClimax and irreversible decision.\n"),
                    _doc_node("Chapter 5 - Thaw", "# Chapter 5: Thaw\n\nAftermath and resonant final image.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Character & Setting Notes", "# Novella Bible\n\nTight cast list and seasonal atmosphere notes.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="fiction_screenplay",
            name="Feature Screenplay (Fountain Format)",
            category=_CAT_FICTION,
            subcategory="Screenwriting",
            description="Industry-standard Fountain 1.1 screenplay starting with Title Page metadata and FADE IN:, sluglines, action, dialogue, and transitions.",
            tags=["screenplay", "fountain", "film", "script", "cinema", "dialogue"],
            word_style_profile="screenplay",
            markdown=(
                "Title: THE SIGNAL IN THE NOISE\n"
                "Credit: Written by\n"
                "Author: Jordan Rivera\n"
                "Draft date: First Draft\n"
                "Contact: scripts@example.com\n\n"
                "FADE IN:\n\n"
                "INT. RADIO OBSERVATORY CONTROL ROOM - NIGHT #1#\n\n"
                "Banks of amber oscilloscopes hum inside a dim concrete bunker. Rain streaks the reinforced glass.\n\n"
                "DR. NORA CHEN (38), sharp-eyed, sleeves rolled up, leans over a scrolling thermal printout. A steady sine wave suddenly splits into crisp prime-number bursts.\n\n"
                "NORA\n"
                "(quietly, to herself)\n"
                "Two. Three. Five. Seven. Eleven.\n\n"
                "The heavy steel door clanks open. SAMIR PATEL (34), night-shift engineer, enters balancing two paper cups of coffee.\n\n"
                "SAMIR\n"
                "Tell me the south dish didn't lock up again.\n\n"
                "NORA\n"
                "Forget the motor, Samir. Look at band four.\n\n"
                "Samir sets the coffee down, leans over the monitor, and freezes.\n\n"
                "EXT. RADIO DISH ARRAY - CONTINUOUS #2#\n\n"
                "Twelve towering parabolic dishes pivot in eerie unison toward a clear patch of stars above the storm clouds.\n\n"
                "CUT TO:\n\n"
                "INT. DIRECTOR'S OFFICE - DAWN #3#\n\n"
                "Morning light slices through Venetian blinds onto a crowded table of printed telemetry.\n\n"
                "FADE OUT.\n"
            ),
            latex=(
                "\\documentclass[12pt,letterpaper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[top=1in,bottom=1in,left=1.5in,right=1in]{geometry}\n"
                "\\usepackage{courier}\n"
                "\\renewcommand{\\familydefault}{\\ttdefault}\n"
                "\\setlength{\\parindent}{0pt}\n"
                "\\newcommand{\\slugline}[1]{\\vspace{1em}\\textbf{\\MakeUppercase{#1}}\\par\\vspace{0.5em}}\n"
                "\\newcommand{\\charcue}[1]{\\vspace{0.8em}\\hspace{2.0in}\\MakeUppercase{#1}\\par}\n"
                "\\newcommand{\\paren}[1]{\\hspace{1.5in}(#1)\\par}\n"
                "\\newcommand{\\dialogue}[1]{\\begin{quote}#1\\end{quote}}\n"
                "\\newcommand{\\transition}[1]{\\vspace{0.8em}\\hfill\\MakeUppercase{#1}\\par}\n\n"
                "\\begin{document}\n"
                "\\begin{center}\n"
                "  \\vspace*{2in}\n"
                "  \\textbf{THE SIGNAL IN THE NOISE}\\\\[1em]\n"
                "  Written by\\\\\n"
                "  Jordan Rivera\\\\[2em]\n"
                "  First Draft\n"
                "\\end{center}\n"
                "\\newpage\n\n"
                "FADE IN:\n\n"
                "\\slugline{INT. RADIO OBSERVATORY CONTROL ROOM - NIGHT}\n"
                "Banks of amber oscilloscopes hum inside a dim concrete bunker. DR. NORA CHEN (38) leans over a scrolling printout as prime-number bursts appear.\n\n"
                "\\charcue{NORA}\n"
                "\\paren{quietly}\n"
                "\\dialogue{Two. Three. Five. Seven. Eleven.}\n\n"
                "SAMIR PATEL (34) enters with two cups of coffee.\n\n"
                "\\charcue{SAMIR}\n"
                "\\dialogue{Tell me the south dish didn't lock up again.}\n\n"
                "\\charcue{NORA}\n"
                "\\dialogue{Forget the motor, Samir. Look at band four.}\n\n"
                "\\slugline{EXT. RADIO DISH ARRAY - CONTINUOUS}\n"
                "Twelve parabolic dishes pivot in unison toward a break in the storm clouds.\n\n"
                "\\transition{FADE OUT.}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Act I - Setup (Pages 1-25)", "FADE IN:\n\nINT. RADIO OBSERVATORY CONTROL ROOM - NIGHT\n\nNora detects the anomalous prime-number signal.\n"),
                    _doc_node("Act II - Confrontation (Pages 26-85)", "EXT. MOUNTAIN ROAD - DAY\n\nCompeting agencies converge on the observatory.\n"),
                    _doc_node("Act III - Resolution (Pages 86-110)", "INT. CONTROL ROOM - DAWN\n\nFinal transmission and resolution.\n\nFADE OUT.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Beat Sheet & Treatment", "# Story Beat Sheet\n\nOpening image, catalyst, midpoint, all is lost, finale.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="fiction_stageplay",
            name="Two-Act Stageplay Script",
            category=_CAT_FICTION,
            subcategory="Playwriting & Theatre",
            description="Dramatic stageplay format with Cast of Characters (Dramatis Personae), Setting, Act/Scene structure, italicized stage directions, and dialogue cues.",
            tags=["stageplay", "play", "theatre", "drama", "script", "dialogue"],
            word_style_profile="screenplay",
            markdown=(
                "# THE READING ROOM\n\n"
                "**A Play in Two Acts**  \n"
                "**by Jordan Rivera**\n\n"
                "## Cast of Characters\n\n"
                "- **ELEANOR VANCE (60s):** Chief archivist, exacting, dry-humored.\n"
                "- **TOBIAS GRANT (30s):** Visiting historian with an unannounced manuscript.\n"
                "- **MARA (20s):** Conservation apprentice who notices everything.\n\n"
                "## Setting\n\n"
                "The oak-paneled manuscript room of a municipal archive on a winter afternoon. Tall bookshelves frame a single green-shaded reading lamp at center stage.\n\n"
                "## Act I — Scene 1\n\n"
                "*(AT RISE: Snow falls softly past the high arched window. ELEANOR inspects a linen folio through cotton gloves. A hesitant knock sounds at stage left.)*\n\n"
                "**ELEANOR:** *(without looking up)* The reading room closes in twenty minutes, and pens remain forbidden.\n\n"
                "**TOBIAS:** *(entering with a weathered leather satchel)* I brought only pencils, Dr. Vance. And a letter your grandfather never catalogued.\n\n"
                "*(ELEANOR pauses, her fingers hovering over the spine of the folio. Lights tighten on center stage.)*\n\n"
                "## Act II — Scene 1\n\n"
                "*(The following morning. The folio lies open beside Tobias's letter. MARA stands near the cataloguing desk holding an index tray.)*\n\n"
                "**MARA:** The watermark matches the 1928 correspondence file—page for page.\n\n"
                "*(BLACKOUT. CURTAIN.)*\n"
            ),
            latex=(
                "\\documentclass[12pt,letterpaper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\newcommand{\\stage}[1]{\\textit{(#1)}}\n"
                "\\newcommand{\\speaks}[2]{\\par\\vspace{0.5em}\\noindent\\textbf{#1:} #2\\par}\n\n"
                "\\title{THE READING ROOM\\\\\\large A Play in Two Acts}\n"
                "\\author{Jordan Rivera}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section*{Cast of Characters}\n"
                "\\begin{itemize}\n"
                "  \\item \\textbf{ELEANOR VANCE (60s):} Chief archivist, exacting and dry-humored.\n"
                "  \\item \\textbf{TOBIAS GRANT (30s):} Visiting historian bearing an uncatalogued letter.\n"
                "  \\item \\textbf{MARA (20s):} Conservation apprentice.\n"
                "\\end{itemize}\n\n"
                "\\section*{Act I, Scene 1}\n"
                "\\stage{AT RISE: Snow falls past the high window. ELEANOR examines a linen folio. A knock sounds at stage left.}\n\n"
                "\\speaks{ELEANOR}{\\stage{without looking up} The reading room closes in twenty minutes, and pens remain forbidden.}\n"
                "\\speaks{TOBIAS}{\\stage{entering} I brought only pencils, Dr. Vance. And a letter your grandfather never catalogued.}\n\n"
                "\\section*{Act II, Scene 1}\n"
                "\\stage{The following morning. MARA inspects an index tray.}\n"
                "\\speaks{MARA}{The watermark matches the 1928 correspondence file, page for page.}\n\n"
                "\\begin{center}\\textbf{CURTAIN}\\end{center}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Cast & Staging Notes", "# Cast of Characters & Setting\n\nCharacter breakdown, props, and lighting cues.\n"),
                    _doc_node("Act I", "# Act I\n\nInciting arrival and archival mystery.\n"),
                    _doc_node("Act II", "# Act II\n\nRevelation, confrontation, and curtain.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Production & Cue Sheet", "# Production Notes\n\nSound, lighting, and costume checklist.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="story_bible",
            name="Fiction World & Series Story Bible",
            category=_CAT_FICTION,
            subcategory="Worldbuilding & Canon",
            description="Master PersonaIndex series bible capturing Setting Geography, Rules of Magic/Tech, Factions, Chronology, Glossary, and Continuity Locks.",
            tags=["story bible", "worldbuilding", "castbook", "series bible", "lore", "canon", "fiction"],
            word_style_profile="manuscript",
            markdown=(
                "# Series Story Bible — The Salt-Clock Chronicles\n\n"
                "**Author:** Jordan Rivera | **Series Scope:** Trilogy (Books I–III)  \n"
                "**Canon Version:** v1.4 | **Primary POV Rule:** Tight Third-Person Limited (Rotating Chapters)\n\n"
                "## 1. Setting & Geography\n\n"
                "The Archipelago of Soren spans seven tidal citadels linked by submerged rail tunnels that flood twice daily at high tide. "
                "Trade depends on solar-distilled freshwater cisterns and brass tide-clocks calibrated to the lunar synodic cycle.\n\n"
                "## 2. World Rules & Hard Constraints\n\n"
                "- **Hard Rule 1 (Cost):** Acoustic resonance engines draw stored tidal pressure; overdrawing fractures the limestone foundations.\n"
                "- **Hard Rule 2 (Communication):** No instantaneous long-range radio; messages travel via heliograph towers or courier skiffs.\n\n"
                "## 3. Factions & Power Matrix\n\n"
                "| Faction | Seat of Power | Public Mandate | Hidden Objective |\n"
                "| :--- | :--- | :--- | :--- |\n"
                "| Tidewright Guild | High Cistern | Maintain rail locks & clocks | Monopolize deep-trench charts |\n"
                "| Harbour Council | Old Pier | Civic taxation & safety | Negotiate mainland autonomy |\n"
                "| Lantern Archivists | Glass Rookery | Preserve historical ledgers | Recover the missing seventh treaty |\n\n"
                "## 4. Master Chronology & Continuity Locks\n\n"
                "- **Year 114:** Great Flood submerges East Causeway.\n"
                "- **Year 148 (Book I Present):** Mara Vance discovers the falsified tide ledger.\n"
                "- **Continuity Lock:** Mara's scar sits above her *left* eyebrow; Tomas wears a silver signet ring, never gold.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{tabularx}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Series Story Bible --- The Salt-Clock Chronicles}\n"
                "\\author{Jordan Rivera}\n"
                "\\date{Canon Version 1.4}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Setting and World Rules}\n"
                "The Archipelago of Soren comprises seven tidal citadels linked by flooded rail tunnels. "
                "Acoustic resonance engines require stored tidal pressure and cannot operate without structural cost.\n\n"
                "\\section{Factions and Motivations}\n"
                "Table~\\ref{tab:factions} tracks institutional power across the archipelago.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Archipelago Factions and Conflicting Agendas}\n"
                "  \\label{tab:factions}\n"
                "  \\begin{tabularx}{\\textwidth}{l l X X}\n"
                "    \\toprule\n"
                "    Faction & Seat & Public Mandate & Hidden Agenda \\\\\n"
                "    \\midrule\n"
                "    Tidewright Guild & High Cistern & Maintain clocks and locks & Monopolize deep-trench charts \\\\\n"
                "    Harbour Council & Old Pier & Civic administration & Secure mainland autonomy \\\\\n"
                "    Lantern Archivists & Glass Rookery & Preserve ledgers & Recover the seventh treaty \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n\n"
                "\\section{Continuity Locks}\n"
                "\\begin{itemize}\n"
                "  \\item Year 114: East Causeway submerged in the Great Flood.\n"
                "  \\item Year 148: Book I opens during the autumn equinox tide.\n"
                "  \\item Visual lock: Mara's scar is above her left eyebrow; Tomas wears silver only.\n"
                "\\end{itemize}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("World & Geography", "# Setting & Geography\n\nClimate, maps, architecture, and daily life.\n"),
                    _doc_node("Rules, Factions & Lore", "# Systems & Factions\n\nHard constraints, politics, economy, and factions matrix.\n"),
                    _doc_node("Master Timeline & Canon Locks", "# Chronology & Continuity Locks\n\nCanonical dates, names, and physical invariants.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Pronunciation & Glossary", "# Glossary\n\nIn-world terms, idioms, and pronunciation guide.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="character_dossier",
            name="Character Profile & Arc Dossier",
            category=_CAT_FICTION,
            subcategory="Character Development",
            description="Deep fiction character sheet covering Core Identity, Ghost/Lie/Need vs Want, Voice Fingerprint, Physical Continuity Locks, Relationships, and 4-Act Transformation Arc.",
            tags=["character", "dossier", "character profile", "character arc", "castbook", "fiction", "novel"],
            word_style_profile="manuscript",
            markdown=(
                "# Character Dossier — Mara Vance\n\n"
                "**Role:** Protagonist | **Age:** 31 | **Occupation:** Junior Tide-Cartographer  \n"
                "**First Appearance:** Chapter 1, Scene 1 (Old Pier Customs House)\n\n"
                "## 1. Psychological Core (Want vs. Need)\n\n"
                "- **External Want:** Recover her late father's sealed tide charts and clear his name.\n"
                "- **Internal Need:** Learn to share risk and trust allies instead of hoarding secrets.\n"
                "- **The Lie She Believes:** *\"If anyone sees the whole map, they will betray you.\"*\n"
                "- **Wound / Ghost:** Public dismissal of her father's warning before the Year 136 sluice collapse.\n\n"
                "## 2. Physical Traits & Voice Fingerprint\n\n"
                "- **Physical Continuity Locks:** Dark curly hair tied with brass pins; faint crescent scar above left eyebrow; ink-stained right index finger.\n"
                "- **Speech Cadence:** Crisp nautical verbs, short declarative clauses under stress, avoids contractions when lying.\n\n"
                "## 3. Character Transformation Arc\n\n"
                "| Story Beat | Emotional State | Choice / Turning Point | Consequence |\n"
                "| :--- | :--- | :--- | :--- |\n"
                "| Act I Hook | Guarded self-reliance | Hides cipher fragment from Tomas | Nearly loses lead in tunnel flood |\n"
                "| Midpoint Shift | Reluctant partnership | Shares partial key to save crew | Uncovers Guild forgery network |\n"
                "| Act III Dark Night | Shattered trust | Confronted with father's compromised deal | Must decide between revenge and civic safety |\n"
                "| Climax Resolution | Principled leadership | Publishes complete charts openly | Breaks Guild monopoly; earns genuine alliance |\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{tabularx}\n\n"
                "\\title{Character Profile \\& Transformation Dossier: Mara Vance}\n"
                "\\author{PersonaIndex Story Reference}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section*{Core Identity \\& Internal Conflict}\n"
                "\\begin{itemize}\n"
                "  \\item \\textbf{Role:} Protagonist (31, Junior Tide-Cartographer).\n"
                "  \\item \\textbf{External Want:} Recover her father's sealed charts and clear his reputation.\n"
                "  \\item \\textbf{Internal Need:} Replace hyper-vigilant secrecy with principled trust.\n"
                "  \\item \\textbf{Physical Locks:} Crescent scar above left eyebrow; brass hairpins.\n"
                "\\end{itemize}\n\n"
                "\\section*{Four-Act Transformation Arc}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Character Arc Progression Across Major Narrative Beats}\n"
                "  \\label{tab:char_arc}\n"
                "  \\begin{tabularx}{\\textwidth}{l l X X}\n"
                "    \\toprule\n"
                "    Beat & State & Pivotal Choice & Consequence \\\\\n"
                "    \\midrule\n"
                "    Act I Hook & Guarded & Hides cipher from Tomas & Nearly loses lead in tunnel flood \\\\\n"
                "    Midpoint & Reluctant ally & Shares partial key & Exposes Guild forgery network \\\\\n"
                "    Dark Night & Betrayed & Faces father's compromise & Chooses civic safety over revenge \\\\\n"
                "    Climax & Leader & Publishes full charts & Breaks monopoly and builds trust \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Identity & Psychology", "# Core Psychology\n\nWant, need, ghost, lie, and fatal flaw.\n"),
                    _doc_node("Voice & Physical Locks", "# Continuity Locks\n\nAppearance invariants, dialogue tics, and signature gestures.\n"),
                    _doc_node("Act-by-Act Arc Matrix", "# Transformation Arc\n\nScene-level emotional and agency milestones.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Relationship Web", "# Relationships\n\nAllies, rivals, mentors, and hidden obligations.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="chapter_outline",
            name="Structured Book / Novel Chapter Outline",
            category=_CAT_FICTION,
            subcategory="Story Architecture",
            description="SeedOutline & ThreadLine scene-by-scene chapter outline tracking POV, Goal-Conflict-Outcome beats, target word counts, setups/payoffs, and act pacing.",
            tags=["chapter outline", "outline", "plot", "beat sheet", "fractalplan", "arcboard", "scene list", "novel"],
            word_style_profile="manuscript",
            markdown=(
                "# Master Chapter & Scene Outline — The Glass Meridian\n\n"
                "**Target Length:** 85,000 words (24 Chapters) | **Structure:** Three-Act / Four-Quadrant  \n"
                "**Logline:** When a junior cartographer discovers that her city's tide tables are being falsified, she must expose a powerful guild before the equinox surge floods the lower wards.\n\n"
                "## Act Overview & Word Budget\n\n"
                "| Act | Chapters | Narrative Function | Target Words | Share (%) |\n"
                "| :--- | :---: | :--- | :---: | :---: |\n"
                "| Act I: Setup & Disruption | Ch. 1–6 | Ordinary world, inciting incident, break into Act II | 21,000 | 25% |\n"
                "| Act II-A: Fun & Escalation | Ch. 7–12 | Investigation, new allies, midpoint reversal | 21,500 | 25% |\n"
                "| Act II-B: Pressure & Collapse | Ch. 13–18 | Tightening traps, betrayal, dark night | 22,500 | 26% |\n"
                "| Act III: Climax & Resolution | Ch. 19–24 | Final choice, floodgate showdown, new equilibrium | 20,000 | 24% |\n\n"
                "## Chapter-by-Chapter Beat Sheet (Sample)\n\n"
                "### Chapter 1: The Altered Ledger (3,400 words)\n"
                "- **POV:** Mara Vance | **Setting:** Old Pier Customs House\n"
                "- **Goal:** Retrieve the archived equinox log before audit lockdown.\n"
                "- **Conflict:** Senior archivist destroys two pages and seals the vault.\n"
                "- **Outcome:** No, and worse — Mara escapes with only a torn cipher margin while guards spot her lantern.\n"
                "- **Setup Planted:** Brass tide-key missing one tooth (pays off in Chapter 14).\n\n"
                "### Chapter 2: Harbour Negotiations (3,200 words)\n"
                "- **POV:** Tomas Lind | **Setting:** East Sluice Ferry\n"
                "- **Goal:** Convince the Harbour Council to inspect the lower retaining wall.\n"
                "- **Conflict:** Guild delegate blocks inspection funds with forged hydrographs.\n"
                "- **Outcome:** Yes, but — Council grants a 48-hour unofficial survey with zero armed escort.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{tabularx}\n\n"
                "\\title{Master Chapter \\& Scene Outline --- The Glass Meridian}\n"
                "\\author{Jordan Rivera}\n"
                "\\date{Target: 85,000 Words (24 Chapters)}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Act Structure and Word-Count Budget}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Four-Quadrant Structural Pacing and Target Word Allocation}\n"
                "  \\label{tab:outline_budget}\n"
                "  \\begin{tabularx}{\\textwidth}{l c X c c}\n"
                "    \\toprule\n"
                "    Act & Chapters & Core Function & Words & Share \\\\\n"
                "    \\midrule\n"
                "    Act I & 1--6 & Setup, inciting incident, point of no return & 21,000 & 25\\% \\\\\n"
                "    Act II-A & 7--12 & Rising investigation and midpoint reversal & 21,500 & 25\\% \\\\\n"
                "    Act II-B & 13--18 & Mounting opposition and dark night of the soul & 22,500 & 26\\% \\\\\n"
                "    Act III & 19--24 & Final gamble, climax, and resolution & 20,000 & 24\\% \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n\n"
                "\\section{Chapter Beat Summaries}\n"
                "\\subsection*{Chapter 1: The Altered Ledger (POV: Mara, 3,400 words)}\n"
                "\\textbf{Goal:} Retrieve the archived equinox log. \\textbf{Conflict:} Vault locked during live inspection. "
                "\\textbf{Outcome:} Escapes with a torn cipher margin while planting the notched brass key setup.\n\n"
                "\\subsection*{Chapter 2: Harbour Negotiations (POV: Tomas, 3,200 words)}\n"
                "\\textbf{Goal:} Secure retaining-wall inspection. \\textbf{Conflict:} Forged Guild hydrographs stall the vote. "
                "\\textbf{Outcome:} Granted a 48-hour unsupervised survey window.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Premise & Act Budget", "# Premise & Pacing Budget\n\nLogline, theme, and four-quadrant word allocations.\n"),
                    _doc_node("Act I Beat Sheet", "# Act I (Chapters 1-6)\n\nGoal-Conflict-Outcome cards for opening chapters.\n"),
                    _doc_node("Act II & III Beat Sheet", "# Acts II & III (Chapters 7-24)\n\nMidpoint reversal, dark night, and climax sequence.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Chekhov Setup-Payoff Ledger", "# Setup & Payoff Tracker\n\nClues planted, target payoff chapters, and open threads.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="poetry_anthology",
            name="Poetry & Literary Anthology Collection",
            category=_CAT_FICTION,
            subcategory="Poetry & Verse",
            description="Typeset poetry collection and verse chapbook with exact line-break preservation, stanzas, epigraph, section dividers, and verse-package LaTeX formatting.",
            tags=["poetry", "poem", "anthology", "verse", "chapbook", "stanza", "literary", "meter"],
            word_style_profile="manuscript",
            markdown=(
                "# Salt & Lanterns: Selected Poems\n\n"
                "**Author:** Naomi Osei  \n"
                "> *\"Hold the small flame steady where the harbour wind turns cold.\"* — Epigraph\n\n"
                "## Section I: Low Tide\n\n"
                "### 1. The Harbour Clock\n\n"
                "Salt crusts the brass meridian at dawn,  \n"
                "Where iron bells count water out to sea;  \n"
                "The night-watch folds the chart the storm has drawn,  \n"
                "And leaves the pier to gulls and memory.\n\n"
                "No lantern asks the tide to keep its word,  \n"
                "Yet every timber leans into the swell,  \n"
                "As quiet as a syllable unheard  \n"
                "Beneath the slow insistence of the bell.\n\n"
                "### 2. Rain on Corrugated Tin\n\n"
                "First one coin tapped against the eaves,  \n"
                "Then silver thousands racing down the slope—  \n"
                "The dry yard drinks, the jacaranda grieves  \n"
                "Its purple petals into sudden hope.\n\n"
                "## Notes on Forms & Meter\n\n"
                "- *The Harbour Clock*: Two quatrains in alternating iambic pentameter (ABAB CDCD).\n"
                "- *Rain on Corrugated Tin*: Single quatrain balancing trochaic opening emphasis with enjambment in line 3.\n"
            ),
            latex=(
                "\\documentclass[11pt,a5paper,oneside]{book}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.85in]{geometry}\n"
                "\\usepackage{verse}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Salt \\& Lanterns: Selected Poems}\n"
                "\\author{Naomi Osei}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\frontmatter\n"
                "\\maketitle\n"
                "\\tableofcontents\n\n"
                "\\mainmatter\n"
                "\\chapter*{Section I: Low Tide}\n\n"
                "\\poemtitle{The Harbour Clock}\n"
                "\\begin{verse}\n"
                "Salt crusts the brass meridian at dawn, \\\\\n"
                "Where iron bells count water out to sea; \\\\\n"
                "The night-watch folds the chart the storm has drawn, \\\\\n"
                "And leaves the pier to gulls and memory. \\!\n\n"
                "No lantern asks the tide to keep its word, \\\\\n"
                "Yet every timber leans into the swell, \\\\\n"
                "As quiet as a syllable unheard \\\\\n"
                "Beneath the slow insistence of the bell. \\!\n"
                "\\end{verse}\n\n"
                "\\poemtitle{Rain on Corrugated Tin}\n"
                "\\begin{verse}\n"
                "First one coin tapped against the eaves, \\\\\n"
                "Then silver thousands racing down the slope--- \\\\\n"
                "The dry yard drinks, the jacaranda grieves \\\\\n"
                "Its purple petals into sudden hope. \\!\n"
                "\\end{verse}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Epigraph & Frontmatter", "# Salt & Lanterns\n\nDedication, epigraph, and sequence notes.\n"),
                    _doc_node("Section I - Low Tide", "# Section I: Low Tide\n\nOpening lyric poems preserving exact stanza line-breaks.\n"),
                    _doc_node("Section II - Highveld Rain", "# Section II: Highveld Rain\n\nSecond thematic movement and closing elegy.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Meter & Imagery Notebook", "# Craft Notes\n\nMetrical drafts, sensory fragments, and prior magazine acknowledgements.\n"),
                ]),
            ],
        ),

        # ------------------------------------------------------------------
        # Category 4: Non-Fiction & Books (7 templates)
        # ------------------------------------------------------------------
        DocumentTemplate(
            id="nonfiction_book",
            name="Non-Fiction Trade / Academic Book",
            category=_CAT_NONFICTION,
            subcategory="Books & Monographs",
            description="Structured non-fiction book manuscript with Preface, Parts, Chapters, key takeaway boxes, tables, and bibliography.",
            tags=["non-fiction", "book", "monograph", "chapters", "trade book", "publishing"],
            word_style_profile="book",
            markdown=(
                "# Designing Resilient Infrastructure in an Age of Complexity\n\n"
                "**Author:** Dr. Samuel Chen\n\n"
                "## Preface\n\n"
                "Every dependable bridge, power grid, and digital registry reflects decades of quiet engineering discipline. "
                "This book examines why complex socio-technical systems fail gracefully—or catastrophically—and distills actionable design principles for practitioners.\n\n"
                "# Part I: Foundations of Resilience\n\n"
                "## Chapter 1: Tight Coupling and Hidden Margins\n\n"
                "Efficiency optimizations frequently trim spare capacity until routine fluctuations trigger cascading outages [@perrow1999].\n\n"
                "> **Key Principle:** Resilience requires observable slack, modular fault boundaries, and rehearsed recovery drills.\n\n"
                "| Design Dimension | Brittle Architecture | Resilient Architecture |\n"
                "| :--- | :--- | :--- |\n"
                "| Failure Mode | Cascading global outage | Isolated graceful degradation |\n"
                "| Feedback Latency | Delayed manual alerts | Continuous automated telemetry |\n\n"
                "# Part II: Practice and Governance\n\n"
                "## Chapter 2: Building Learning Organizations\n\n"
                "Blameless post-incident reviews convert minor near-misses into structural safeguards.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper,oneside]{book}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1.1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Designing Resilient Infrastructure in an Age of Complexity}\n"
                "\\author{Samuel Chen}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\frontmatter\n"
                "\\maketitle\n"
                "\\tableofcontents\n"
                "\\chapter{Preface}\n"
                "This book investigates why complex socio-technical systems fail gracefully or catastrophically and distills practical design principles.\n\n"
                "\\mainmatter\n"
                "\\part{Foundations of Resilience}\n"
                "\\chapter{Tight Coupling and Hidden Margins}\n"
                "Optimization without slack increases vulnerability to cascading failure \\cite{perrow1999}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Brittle vs. Resilient System Characteristics}\n"
                "  \\begin{tabular}{l l l}\n"
                "    \\toprule\n"
                "    Dimension & Brittle & Resilient \\\\\n"
                "    \\midrule\n"
                "    Failure Mode & Cascading outage & Graceful degradation \\\\\n"
                "    Feedback & Delayed alerts & Continuous telemetry \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\part{Practice and Governance}\n"
                "\\chapter{Building Learning Organizations}\n"
                "Blameless post-incident reviews turn near-misses into lasting institutional safeguards.\n\n"
                "\\backmatter\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Preface", "# Preface\n\nWhy this book matters and who it serves.\n"),
                    _folder_node("Part I - Foundations", [
                        _doc_node("Chapter 1 - Tight Coupling", "# Chapter 1: Tight Coupling and Hidden Margins\n\nCore thesis and historical examples.\n"),
                    ]),
                    _folder_node("Part II - Practice", [
                        _doc_node("Chapter 2 - Learning Organizations", "# Chapter 2: Building Learning Organizations\n\nCase studies and practitioner playbooks.\n"),
                    ]),
                ]),
                _folder_node("Research", [
                    _doc_node("Interview Transcripts & Sources", "# Sources\n\nPrimary interviews, citations, and permissions log.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="nonfiction_memoir",
            name="Memoir & Biography Manuscript",
            category=_CAT_NONFICTION,
            subcategory="Life Writing",
            description="Narrative non-fiction memoir template with Author's Note, Prologue, chronological/thematic chapters, Epilogue, and Acknowledgements.",
            tags=["memoir", "biography", "autobiography", "non-fiction", "life writing", "book"],
            word_style_profile="book",
            markdown=(
                "# Letters from the Highveld\n\n"
                "**A Memoir by** Naomi Osei\n\n"
                "## Author's Note\n\n"
                "This memoir recounts lived events as faithfully as memory, journals, and family correspondence allow. "
                "Certain names and identifying details of private individuals have been changed to protect their privacy.\n\n"
                "## Prologue\n\n"
                "Every October, just before the first summer thunderstorm broke across the ridge, my grandmother aired out the tin trunk of letters on the veranda.\n\n"
                "# Chapter 1: The Tin Trunk\n\n"
                "The envelopes were bound with faded cotton ribbon and carried postmarks from three continents. "
                "Learning to read their sloping fountain-pen script was my earliest lesson in geography and patience.\n\n"
                "# Chapter 2: Crossing Over\n\n"
                "Packing a single suitcase for university felt less like leaving home than carrying an entire conversation into a quieter room.\n\n"
                "## Epilogue\n\n"
                "Years later, returning to the same veranda after an autumn rain, the scent of wet eucalyptus brought every voice back intact.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper,oneside]{book}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1.15in]{geometry}\n"
                "\\usepackage{setspace}\n"
                "\\onehalfspacing\n\n"
                "\\title{Letters from the Highveld\\\\\\large A Memoir}\n"
                "\\author{Naomi Osei}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\frontmatter\n"
                "\\maketitle\n"
                "\\chapter*{Author's Note}\n"
                "This narrative reflects lived experiences reconstructed from personal journals and family letters. Selected private names have been altered.\n\n"
                "\\mainmatter\n"
                "\\chapter*{Prologue}\n"
                "Every October, before the first summer storm broke across the ridge, my grandmother aired the tin trunk of letters on the veranda.\n\n"
                "\\chapter{The Tin Trunk}\n"
                "Bound with faded cotton ribbon, those envelopes carried postmarks from three continents and taught me how stories endure across distance.\n\n"
                "\\chapter{Crossing Over}\n"
                "Packing a single suitcase for university felt like carrying a lifelong conversation into a new chapter.\n\n"
                "\\chapter*{Epilogue}\n"
                "Years later, the scent of wet eucalyptus after autumn rain returned every memory intact.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Author's Note & Prologue", "# Author's Note & Prologue\n\nFraming note and opening scene.\n"),
                    _doc_node("Chapter 1 - Early Landscapes", "# Chapter 1: The Tin Trunk\n\nChildhood scenes and formative family archive.\n"),
                    _doc_node("Chapter 2 - Turning Points", "# Chapter 2: Crossing Over\n\nTransition, challenge, and personal growth.\n"),
                    _doc_node("Epilogue & Acknowledgements", "# Epilogue\n\nReflection and gratitude.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Chronology & Family Dates", "# Timeline\n\nKey dates, photographs, and archival letters.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="nonfiction_case_study",
            name="Empirical Case Study Report",
            category=_CAT_NONFICTION,
            subcategory="Applied Research & Business",
            description="Structured case study with Executive Summary, Context, Challenge, Intervention, Quantitative KPI Impact table, and Transferable Lessons.",
            tags=["case study", "report", "evaluation", "business", "clinical", "outcomes"],
            word_style_profile="standard",
            markdown=(
                "# Case Study: Modernizing Rural Clinic Cold-Chain Telemetry\n\n"
                "**Organization:** Regional Public Health Network  \n"
                "**Study Period:** January 2025 – December 2025  \n"
                "**Prepared by:** Applied Operations Research Group\n\n"
                "## Executive Summary\n\n"
                "Across 18 rural primary-care clinics, intermittent grid outages previously caused 11.4% annual vaccine spoilage due to delayed excursion alerts. "
                "Deploying solar-buffered cellular temperature loggers cut spoilage to 1.2% within twelve months and reduced manual logging labor by 6.5 hours per clinic per week.\n\n"
                "## 1. Background and Context\n\n"
                "Clinics located more than 80 km from regional depots relied on paper refrigerator logs checked twice daily, leaving overnight power failures undetected until morning.\n\n"
                "## 2. Intervention Design\n\n"
                "- Installed dual-probe low-power IoT sensors with 72-hour battery backup.\n"
                "- Configured SMS escalation thresholds (< 2 °C or > 8 °C for > 15 minutes).\n"
                "- Trained nursing coordinators on standardized contingency ice-pack transfer.\n\n"
                "## 3. Quantitative Outcomes\n\n"
                "| Performance Indicator | Baseline (2024) | Post-Intervention (2025) | Relative Change |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Annual Dose Spoilage (%) | 11.4% | 1.2% | -89.5% |\n"
                "| Mean Alert Response Time (min) | 410 | 22 | -94.6% |\n"
                "| Weekly Staff Logging Hours/Clinic | 7.5 | 1.0 | -86.7% |\n\n"
                "## 4. Lessons Learned and Transferability\n\n"
                "SMS-first alerting outperformed smartphone push apps in low-bandwidth zones. The deployment playbook is directly transferable to regional blood-bank storage.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Case Study: Modernizing Rural Clinic Cold-Chain Telemetry}\n"
                "\\author{Applied Operations Research Group}\n"
                "\\date{2025 Evaluation Report}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section*{Executive Summary}\n"
                "Deploying solar-buffered temperature telemetry across 18 rural clinics reduced annual vaccine spoilage from 11.4\\% to 1.2\\% while cutting manual logging time by 86.7\\%.\n\n"
                "\\section{Background and Challenge}\n"
                "Paper logs checked twice daily failed to detect overnight grid outages in time to protect temperature-sensitive stock.\n\n"
                "\\section{Intervention}\n"
                "Low-power dual-probe sensors with 72-hour battery backup and automated SMS escalation were installed across all 18 facilities.\n\n"
                "\\section{Quantitative Outcomes}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{12-Month Cold-Chain Performance Impact}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Indicator & Baseline & Post-Intervention & Change \\\\\n"
                "    \\midrule\n"
                "    Annual Spoilage (\\%) & 11.4\\% & 1.2\\% & $-89.5\\%$ \\\\\n"
                "    Alert Response (min) & 410 & 22 & $-94.6\\%$ \\\\\n"
                "    Staff Logging (hr/wk) & 7.5 & 1.0 & $-86.7\\%$ \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Lessons Learned}\n"
                "SMS escalation proved far more reliable than data-dependent apps in low-connectivity districts.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Executive Summary & Context", "# Executive Summary\n\nProblem, intervention, and headline KPI gain.\n"),
                    _doc_node("Methodology & Outcomes", "# Outcomes\n\nQuantitative metrics and stakeholder feedback.\n"),
                    _doc_node("Lessons & Recommendations", "# Recommendations\n\nTransferability and scaling playbook.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("KPI Raw Data Notes", "# KPI Sources\n\nAudit trail of baseline and post-intervention figures.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="nonfiction_grant_proposal",
            name="Research Grant Proposal (Specific Aims & Budget)",
            category=_CAT_NONFICTION,
            subcategory="Funding & Grants",
            description="Competitive grant application with Project Summary, Specific Aims 1–3, Significance & Innovation, Milestones Gantt table, Budget Justification, and Ethics/DMP.",
            tags=["grant", "proposal", "funding", "specific aims", "budget", "nih", "erc", "nrf"],
            word_style_profile="academic",
            markdown=(
                "# Grant Proposal: Open-Source Genomic Surveillance Analytics for Emerging Pathogens\n\n"
                "**Principal Investigator:** Prof. Amara Okafor  \n"
                "**Host Institution:** Centre for Computational Health Sciences  \n"
                "**Requested Duration:** 36 Months | **Total Requested Budget:** USD 480,000\n\n"
                "## 1. Project Summary\n\n"
                "Rapid genomic surveillance requires portable, low-compute analytical workflows capable of running reliably in decentralized public health laboratories. "
                "We will design, benchmark, and deploy an offline-first containerized pipeline that halves turnaround time from raw sequencing reads to quality-assured lineage reports.\n\n"
                "## 2. Specific Aims\n\n"
                "- **Aim 1:** Develop a deterministic, memory-bounded assembly and variant-calling workflow validated on multi-center control panels.\n"
                "- **Aim 2:** Calibrate interpretable outbreak-clustering models resilient to missing metadata and uneven sampling.\n"
                "- **Aim 3:** Deliver hands-on bioinformatics training and open-source software adoption across six partner regional laboratories.\n\n"
                "## 3. Significance and Innovation\n\n"
                "Existing cloud-tethered platforms fail during bandwidth disruptions and raise national data-sovereignty concerns. Our architecture runs identically on modest local servers and HPC clusters.\n\n"
                "## 4. Milestones and Timeline\n\n"
                "| Milestone | Year 1 | Year 2 | Year 3 | Deliverable |\n"
                "| :--- | :---: | :---: | :---: | :--- |\n"
                "| M1: Core Containerized Pipeline | Q1–Q4 | — | — | Zenodo DOI Release v1.0 |\n"
                "| M2: Multi-Site Validation Study | — | Q1–Q4 | — | Peer-Reviewed Publication |\n"
                "| M3: Regional Lab Workshops | — | Q3–Q4 | Q1–Q4 | 6 Trained Partner Sites |\n\n"
                "## 5. Budget Summary\n\n"
                "| Budget Category | Year 1 (USD) | Year 2 (USD) | Year 3 (USD) | Total (USD) |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Personnel (Postdoc & Engineer) | 110,000 | 115,000 | 120,000 | 345,000 |\n"
                "| Compute & Storage Hardware | 45,000 | 10,000 | 10,000 | 65,000 |\n"
                "| Partner Workshops & Open Access | 20,000 | 25,000 | 25,000 | 70,000 |\n"
                "| **Total Direct Costs** | **175,000** | **150,000** | **155,000** | **480,000** |\n\n"
                "## 6. Ethics, Risk Mitigation, and Data Management Plan\n\n"
                "All software will be released under the MIT license; de-identified benchmark datasets will follow FAIR principles under institutional ethics governance.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.95in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Research Grant Proposal:\\\\Open-Source Genomic Surveillance Analytics for Emerging Pathogens}\n"
                "\\author{Principal Investigator: Prof. Amara Okafor\\\\Centre for Computational Health Sciences}\n"
                "\\date{Duration: 36 Months \\quad | \\quad Requested: USD 480,000}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Project Summary}\n"
                "We will build and validate an offline-first containerized surveillance workflow that halves turnaround time from raw reads to quality-assured reports across decentralized laboratories.\n\n"
                "\\section{Specific Aims}\n"
                "\\begin{enumerate}\n"
                "  \\item \\textbf{Aim 1:} Engineer a deterministic, memory-bounded assembly and variant workflow.\n"
                "  \\item \\textbf{Aim 2:} Calibrate outbreak-clustering models robust to sparse sampling.\n"
                "  \\item \\textbf{Aim 3:} Deploy training and software adoption across six partner laboratories.\n"
                "\\end{enumerate}\n\n"
                "\\section{Budget Summary}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Three-Year Direct Cost Budget (USD)}\n"
                "  \\begin{tabular}{l r r r r}\n"
                "    \\toprule\n"
                "    Category & Year 1 & Year 2 & Year 3 & Total \\\\\n"
                "    \\midrule\n"
                "    Personnel & 110,000 & 115,000 & 120,000 & 345,000 \\\\\n"
                "    Compute \\& Storage & 45,000 & 10,000 & 10,000 & 65,000 \\\\\n"
                "    Workshops \\& Publishing & 20,000 & 25,000 & 25,000 & 70,000 \\\\\n"
                "    \\midrule\n"
                "    \\textbf{Total} & \\textbf{175,000} & \\textbf{150,000} & \\textbf{155,000} & \\textbf{480,000} \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Data Management and Ethics}\n"
                "Code will be published under the MIT License and de-identified benchmark artifacts archived under FAIR standards.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("1. Specific Aims & Summary", "# Specific Aims\n\nOne-page Specific Aims and lay summary.\n"),
                    _doc_node("2. Research Strategy", "# Research Strategy\n\nSignificance, innovation, preliminary data, and approach.\n"),
                    _doc_node("3. Timeline & Budget", "# Timeline & Budget\n\nMilestones Gantt table and line-item justification.\n"),
                    _doc_node("4. Ethics & Data Management", "# Governance & DMP\n\nEthics compliance, risk register, and FAIR data plan.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Funder Call Guidelines", "# Call Requirements\n\nPage limits, eligibility criteria, and submission deadlines.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="nonfiction_policy_brief",
            name="Evidence-Based Policy Brief",
            category=_CAT_NONFICTION,
            subcategory="Public Policy & Governance",
            description="Concise decision-maker policy brief with Key Takeaways callout, Evidence Indicators table, Policy Options trade-offs, and Actionable Recommendations.",
            tags=["policy brief", "government", "public health", "governance", "recommendations", "advocacy"],
            word_style_profile="standard",
            markdown=(
                "# Policy Brief: Strengthening Cross-Border Health Data Sovereignty and Interoperability\n\n"
                "**Policy Series:** Brief No. 2026-07  \n"
                "**Prepared by:** Centre for Science Policy and Digital Governance  \n"
                "**Target Audience:** Ministries of Health, Research Ethics Committees, and National Data Regulators\n\n"
                "> **Key Policy Takeaways**\n"
                "> 1. Federated analytics enables multi-country clinical studies without exporting raw personal genomic data.\n"
                "> 2. Harmonized ethics reciprocity cuts multi-site study approval delays by up to 55%.\n"
                "> 3. Public investment in regional compute nodes yields long-term cost savings over recurring cloud egress fees.\n\n"
                "## 1. Policy Context and Problem Statement\n\n"
                "National privacy statutes rightly protect citizens' sensitive health records, yet fragmented cross-border transfer rules often stall urgent collaborative research on rare and infectious diseases.\n\n"
                "## 2. Empirical Evidence Summary\n\n"
                "| Governance Model | Ethics Approval Median (Months) | Raw Data Export Required? | Local Capacity Retention |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Ad-Hoc Bilateral Transfer | 14.5 | Yes | Low |\n"
                "| Federated Regional Standard | 6.2 | No (Summary Stats Only) | High |\n\n"
                "## 3. Policy Recommendations\n\n"
                "1. **Adopt Federated Analysis Standards:** Endorse containerized code-to-data execution for regulated clinical cohorts.\n"
                "2. **Establish Ethics Mutual Recognition:** Create a shared template for multi-institution data-use agreements.\n"
                "3. **Fund Regional Compute Infrastructure:** Allocate multi-year maintenance grants for sovereign academic HPC centres.\n\n"
                "## 4. Implementation Monitoring\n\n"
                "Track annual approval turnaround times, percentage of studies using federated workflows, and regional researcher co-authorship parity.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.95in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Policy Brief No. 2026-07:\\\\Strengthening Health Data Sovereignty and Interoperability}\n"
                "\\author{Centre for Science Policy and Digital Governance}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section*{Executive Summary and Key Takeaways}\n"
                "\\begin{itemize}\n"
                "  \\item Federated code-to-data analytics supports collaboration without exporting raw sensitive records.\n"
                "  \\item Harmonized ethics reciprocity reduces multi-site approval delays by over half.\n"
                "  \\item Regional compute investments build sustainable sovereign research capacity.\n"
                "\\end{itemize}\n\n"
                "\\section{Policy Context}\n"
                "Balancing strict personal data protection with timely multi-country clinical research requires standardized technical and legal safeguards.\n\n"
                "\\section{Comparative Evidence}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Comparison of Cross-Border Governance Models}\n"
                "  \\begin{tabular}{l c c c}\n"
                "    \\toprule\n"
                "    Model & Approval (Mo.) & Raw Export? & Local Capacity \\\\\n"
                "    \\midrule\n"
                "    Ad-Hoc Bilateral & 14.5 & Yes & Low \\\\\n"
                "    Federated Standard & 6.2 & No & High \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Actionable Recommendations}\n"
                "\\begin{enumerate}\n"
                "  \\item Endorse federated containerized analytics for regulated cohorts.\n"
                "  \\item Establish mutual-recognition templates across national research ethics boards.\n"
                "  \\item Fund sovereign regional HPC infrastructure and technical stewardship.\n"
                "\\end{enumerate}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Executive Takeaways", "# Key Policy Takeaways\n\nThree high-impact bullets for decision-makers.\n"),
                    _doc_node("Context & Evidence", "# Context & Evidence\n\nProblem scope and comparative policy indicators.\n"),
                    _doc_node("Recommendations & Monitoring", "# Recommendations\n\nActionable steps, responsible ministries, and KPIs.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Statutes & Stakeholder Notes", "# Legal & Policy Citations\n\nRelevant privacy statutes and consultation notes.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="grant_budget_tco",
            name="Academic Grant Budget & Institutional TCO Analysis",
            category=_CAT_NONFICTION,
            subcategory="Funding & Financial Modeling",
            description="Multi-year research grant budget, cost-to-aim mapping, indirect-cost reconciliation, and 3-year institutional Total Cost of Ownership (TCO) comparison.",
            tags=["grant budget", "tco", "financial model", "budget justification", "funding", "gridcalc", "research ops"],
            word_style_profile="standard",
            markdown=(
                "# Multi-Year Research Grant Budget & 3-Year Institutional TCO Analysis\n\n"
                "**Project Title:** Air-Gapped Clinical Variant Interpretation Platform  \n"
                "**Budget Horizon:** Years 1–3 (2026–2029) | **Currency:** USD  \n"
                "**Linked Proposal:** Specific Aims 1–3 | **Indirect Cost Rate:** 15.0% (Institutional Cap)\n\n"
                "## 1. Direct & Indirect Budget Summary\n\n"
                "| Budget Category | Linked Aim | Year 1 ($) | Year 2 ($) | Year 3 ($) | 3-Year Total ($) |\n"
                "| :--- | :---: | :---: | :---: | :---: | :---: |\n"
                "| Senior Personnel & Fellows (1.5 FTE) | Aims 1–3 | 84,000 | 87,360 | 90,854 | 262,214 |\n"
                "| On-Premise Compute & NVMe Storage | Aims 1–2 | 28,500 | 4,000 | 4,000 | 36,500 |\n"
                "| Orthogonal Wet-Lab Validation | Aim 3 | 12,000 | 18,000 | 15,000 | 45,000 |\n"
                "| Open-Access Publication & Travel | Aims 1–3 | 4,500 | 6,000 | 7,500 | 18,000 |\n"
                "| **Total Direct Costs** | — | **129,000** | **115,360** | **117,354** | **361,714** |\n"
                "| Institutional Indirects (15%) | — | 19,350 | 17,304 | 17,603 | 54,257 |\n"
                "| **Grand Total Requested** | — | **148,350** | **132,664** | **134,957** | **415,971** |\n\n"
                "## 2. 3-Year Institutional TCO: On-Premise Open Stack vs. Commercial Cloud\n\n"
                "| Cost Driver | Local Open Stack ($) | Commercial SaaS Cloud ($) | 3-Year Savings ($) |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Software & Seat Licensing | 0 | 72,000 | 72,000 |\n"
                "| Compute & Egress Charges | 36,500 | 89,400 | 52,900 |\n"
                "| Privacy & Compliance Overhead | 6,000 | 24,000 | 18,000 |\n"
                "| **Total 3-Year TCO** | **42,500** | **185,400** | **142,900 (77.1%)** |\n\n"
                "## 3. Budget Justification Notes\n\n"
                "Every line item maps directly to Specific Aims 1–3, with front-loaded capital compute in Year 1 eliminating recurring egress charges in Years 2–3.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.9in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Multi-Year Grant Budget \\& Institutional TCO Analysis}\n"
                "\\author{Research Finance \\& Principal Investigator Office}\n"
                "\\date{2026--2029 Budget Cycle}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section{Three-Year Direct and Indirect Budget}\n"
                "Table~\\ref{tab:grant_budget} reconciles personnel, infrastructure, validation, and indirect costs across Specific Aims 1--3.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Three-Year Grant Budget Summary Mapped to Specific Aims (USD)}\n"
                "  \\label{tab:grant_budget}\n"
                "  \\begin{tabular}{l c r r r r}\n"
                "    \\toprule\n"
                "    Category & Aim & Year 1 & Year 2 & Year 3 & Total \\\\\n"
                "    \\midrule\n"
                "    Personnel (1.5 FTE) & 1--3 & 84,000 & 87,360 & 90,854 & 262,214 \\\\\n"
                "    Local Compute \\& Storage & 1--2 & 28,500 & 4,000 & 4,000 & 36,500 \\\\\n"
                "    Wet-Lab Validation & 3 & 12,000 & 18,000 & 15,000 & 45,000 \\\\\n"
                "    Dissemination \\& Travel & 1--3 & 4,500 & 6,000 & 7,500 & 18,000 \\\\\n"
                "    \\midrule\n"
                "    Total Direct Costs & --- & 129,000 & 115,360 & 117,354 & 361,714 \\\\\n"
                "    Indirect Costs (15\\%) & --- & 19,350 & 17,304 & 17,603 & 54,257 \\\\\n"
                "    \\textbf{Grand Total} & --- & \\textbf{148,350} & \\textbf{132,664} & \\textbf{134,957} & \\textbf{415,971} \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Institutional TCO Comparison}\n"
                "Deploying an air-gapped open-source stack lowers 3-year institutional TCO from \\$185,400 to \\$42,500 (77.1\\% net savings) while guaranteeing data sovereignty.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Budget Tables & Totals", "# Grant Budget Summary\n\nDirect, indirect, and aim-linked multi-year line items.\n"),
                    _doc_node("Institutional TCO Model", "# 3-Year TCO Comparison\n\nOn-premise open tooling vs. cloud SaaS cost sensitivity analysis.\n"),
                    _doc_node("Budget Justification Narrative", "# Budget Justification\n\nFTE allocations, vendor quotes, and audit compliance notes.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Vendor Quotes & Salary Scales", "# Cost Basis\n\nInstitutional salary bands, inflation rates, and hardware quotes.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="ebook_frontmatter",
            name="E-Book & Print Frontmatter / Copyright Pack",
            category=_CAT_NONFICTION,
            subcategory="Publishing & Production",
            description="Bookwright publishing frontmatter and backmatter kit with Half-Title, Copyright/ISBN Imprint Page, Dedication, Author Bio, Colophon, and EPUB Accessibility Statement.",
            tags=["ebook", "epub", "frontmatter", "copyright", "isbn", "colophon", "pressforge", "publishing", "print"],
            word_style_profile="book",
            markdown=(
                "# Designing Resilient Infrastructure\n\n"
                "*Half-Title & Bookwright Publishing Metadata Pack*\n\n"
                "---\n\n"
                "## Copyright & Imprint Page\n\n"
                "**Designing Resilient Infrastructure: Principles for Local-First Systems**  \n"
                "Copyright © 2026 by Samuel Chen. All rights reserved.\n\n"
                "First Edition: March 2026  \n"
                "Published by Meridian Independent Press, Johannesburg  \n"
                "**Print ISBN (Hardcover):** 978-0-000000-01-4  \n"
                "**Print ISBN (Paperback):** 978-0-000000-02-1  \n"
                "**EPUB ISBN:** 978-0-000000-03-8  \n"
                "**Cataloguing-in-Publication:** Systems Engineering — Reliability — Software Architecture.\n\n"
                "No part of this publication may be reproduced without written permission of the publisher, except for brief quotations in scholarly reviews.\n\n"
                "## Dedication\n\n"
                "*For the quiet engineers who keep the lights on and the archives intact.*\n\n"
                "## Accessibility & EPUB 3 Conformance\n\n"
                "- Reflowable EPUB 3.2 with semantic navigation landmarks, structural headings, and descriptive `alt` text on every vector diagram.\n"
                "- High-contrast Okabe–Ito colourblind-safe figures verified for e-ink and dark-mode readers.\n\n"
                "## About the Author & Colophon\n\n"
                "**Dr. Samuel Chen** leads systems reliability research and advises public infrastructure programmes. "
                "Typeset offline with Multi-Writer Bookwright in Linux Libertine and Fira Mono.\n"
            ),
            latex=(
                "\\documentclass[11pt,a5paper,oneside]{book}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.85in]{geometry}\n"
                "\\usepackage{hyperref}\n\n"
                "\\begin{document}\n"
                "\\frontmatter\n"
                "\\thispagestyle{empty}\n"
                "\\vspace*{4cm}\n"
                "\\begin{center}\n"
                "  {\\LARGE\\bfseries Designing Resilient Infrastructure}\\par\\vspace{1em}\n"
                "  {\\large Principles for Local-First Systems}\\par\\vspace{2em}\n"
                "  {\\normalsize Samuel Chen}\n"
                "\\end{center}\n"
                "\\newpage\n\n"
                "\\thispagestyle{empty}\n"
                "\\vspace*{\\fill}\n"
                "\\noindent\\small\n"
                "\\textbf{Designing Resilient Infrastructure}\\\\\n"
                "Copyright \\copyright{} 2026 by Samuel Chen. All rights reserved.\\par\\vspace{0.6em}\n"
                "First Edition, March 2026 --- Meridian Independent Press\\\\\n"
                "Paperback ISBN: 978-0-000000-02-1 \\quad $|$ \\quad EPUB ISBN: 978-0-000000-03-8\\par\\vspace{0.6em}\n"
                "Reflowable EPUB 3.2 compliant with full semantic navigation and descriptive figure alt text.\n"
                "\\newpage\n\n"
                "\\chapter*{Dedication}\n"
                "\\textit{For the quiet engineers who keep the lights on and the archives intact.}\n\n"
                "\\backmatter\n"
                "\\chapter*{About the Author \\& Colophon}\n"
                "Dr. Samuel Chen researches fault-tolerant systems. Typeset offline with Multi-Writer Bookwright.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Title & Copyright Imprint", "# Copyright & ISBN Page\n\nImprint details, ISBNs, CIP data, and licensing terms.\n"),
                    _doc_node("Dedication & Epigraph", "# Dedication\n\nDedication, epigraph, and acknowledgements.\n"),
                    _doc_node("Author Bio & Colophon", "# Backmatter & Colophon\n\nAuthor biography, EPUB accessibility statement, and typesetting note.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Bookwright Distribution Specs", "# Print & EPUB Specs\n\nTrim size, bleed margins, spine width, and retailer metadata.\n"),
                ]),
            ],
        ),

        # ------------------------------------------------------------------
        # Category 5: Professional & Correspondence (9 templates)
        # ------------------------------------------------------------------
        DocumentTemplate(
            id="prof_academic_cv",
            name="Academic Curriculum Vitae (CV)",
            category=_CAT_PROFESSIONAL,
            subcategory="Career & Academic Applications",
            description="Comprehensive academic CV covering Appointments, Education, Publications, Grants, Teaching & Supervision, Presentations, Service, and Referees.",
            tags=["cv", "curriculum vitae", "academic cv", "faculty", "postdoc", "career"],
            word_style_profile="cv",
            markdown=(
                "# Dr. Elena M. Vasquez\n\n"
                "**Position:** Postdoctoral Research Fellow, Computational Systems Biology  \n"
                "**Email:** e.vasquez@example.edu | **ORCID:** 0000-0002-1825-0097 | **GitHub:** github.com/evasquez-lab  \n"
                "**Location:** Johannesburg, South Africa\n\n"
                "## Research Interests\n\n"
                "Statistical genomics, reproducible high-performance bioinformatics workflows, calibrated machine learning for clinical variant prioritization.\n\n"
                "## Education\n\n"
                "- **PhD in Bioinformatics**, Northbridge University (2021 – 2025)  \n"
                "  *Thesis:* Calibrated Ensemble Algorithms for Structural Variant Discovery. Supervisors: Prof. S. Chen, Prof. A. Okafor.\n"
                "- **MSc in Applied Mathematics (Distinction)**, Northbridge University (2019 – 2021)\n"
                "- **BSc (Hons) in Computer Science**, Meridian University (2015 – 2018)\n\n"
                "## Peer-Reviewed Publications\n\n"
                "1. **Vasquez, E. M.**, Chen, S., & Okafor, A. (2025). Calibrated multi-caller variant harmonization at cohort scale. *Journal of Computational Biology*, 32(4), 210–225.\n"
                "2. **Vasquez, E. M.**, & Patel, M. (2024). Reproducible container pipelines on shared HPC clusters. *Open Research Software*, 12(1), 14.\n\n"
                "## Grants, Fellowships, and Awards\n\n"
                "| Year | Award / Fellowship | Funder | Amount |\n"
                "| :---: | :--- | :--- | :---: |\n"
                "| 2025 | Early-Career Research Fellowship | National Science Foundation | USD 95,000 |\n"
                "| 2023 | Best Doctoral Paper Award | International Bioinformatics Symposium | USD 2,500 |\n\n"
                "## Teaching and Supervision\n\n"
                "- **Guest Lecturer**, *Statistical Computing & Reproducible Workflows* (Postgraduate, 2024–2025)\n"
                "- **Co-Supervisor**, 2 MSc and 3 Honours research dissertations (2023–2025)\n\n"
                "## Academic Service and Technical Skills\n\n"
                "- **Peer Reviewer:** *Bioinformatics*, *PLOS Computational Biology*, *BMC Genomics*\n"
                "- **Technical Stack:** Python, R, Nextflow DSL2, Singularity/Docker, SLURM, SQLite, LaTeX\n\n"
                "## Referees\n\n"
                "Available upon request (full institutional contact details provided separately).\n"
            ),
            latex=(
                "\\documentclass[10.5pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.8in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{enumitem}\n"
                "\\pagestyle{empty}\n\n"
                "\\begin{document}\n"
                "\\begin{center}\n"
                "  {\\LARGE\\bfseries Dr. Elena M. Vasquez}\\\\[0.3em]\n"
                "  Postdoctoral Research Fellow --- Computational Systems Biology\\\\\n"
                "  \\texttt{e.vasquez@example.edu} \\quad $|$ \\quad ORCID: 0000-0002-1825-0097 \\quad $|$ \\quad Johannesburg, South Africa\n"
                "\\end{center}\n"
                "\\hrule\\vspace{0.8em}\n\n"
                "\\section*{Education}\n"
                "\\begin{itemize}[leftmargin=1.2em]\n"
                "  \\item \\textbf{PhD in Bioinformatics}, Northbridge University \\hfill 2021--2025\\\\\n"
                "  \\textit{Thesis:} Calibrated Ensemble Algorithms for Structural Variant Discovery.\n"
                "  \\item \\textbf{MSc in Applied Mathematics (Distinction)}, Northbridge University \\hfill 2019--2021\n"
                "  \\item \\textbf{BSc (Hons) in Computer Science}, Meridian University \\hfill 2015--2018\n"
                "\\end{itemize}\n\n"
                "\\section*{Selected Peer-Reviewed Publications}\n"
                "\\begin{enumerate}[leftmargin=1.5em]\n"
                "  \\item \\textbf{Vasquez, E. M.}, Chen, S., \\& Okafor, A. (2025). Calibrated multi-caller variant harmonization at cohort scale. \\textit{Journal of Computational Biology}, 32(4), 210--225.\n"
                "  \\item \\textbf{Vasquez, E. M.}, \\& Patel, M. (2024). Reproducible container pipelines on shared HPC clusters. \\textit{Open Research Software}, 12(1), 14.\n"
                "\\end{enumerate}\n\n"
                "\\section*{Grants and Fellowships}\n"
                "\\begin{itemize}[leftmargin=1.2em]\n"
                "  \\item Early-Career Research Fellowship, National Science Foundation (USD 95,000) \\hfill 2025\n"
                "  \\item Best Doctoral Paper Award, International Bioinformatics Symposium \\hfill 2023\n"
                "\\end{itemize}\n\n"
                "\\section*{Teaching, Service, and Technical Skills}\n"
                "Guest Lecturer in Statistical Computing; Co-supervisor for 5 postgraduate students; Peer Reviewer for \\textit{Bioinformatics} and \\textit{PLOS Computational Biology}.\\\\\n"
                "\\textbf{Skills:} Python, R, Nextflow DSL2, Singularity/Docker, SLURM, SQLite, \\LaTeX.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Header & Education", "# Academic Profile & Education\n\nContact details, ORCID, appointments, and degrees.\n"),
                    _doc_node("Publications & Grants", "# Publications & Grants\n\nPeer-reviewed papers, preprints, and fellowships.\n"),
                    _doc_node("Teaching, Service & Skills", "# Teaching & Service\n\nCourses taught, supervision, reviewing, and referees.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Publication Metrics Archive", "# Publication Archive\n\nDOIs, citation links, and conference abstracts.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="prof_industry_resume",
            name="Industry Technical / Executive Résumé",
            category=_CAT_PROFESSIONAL,
            subcategory="Career & Job Applications",
            description="Concise 1–2 page ATS-friendly industry résumé emphasizing quantified engineering/business impact, core stack, and selected projects.",
            tags=["resume", "résumé", "industry", "job", "ats", "engineering", "career"],
            word_style_profile="cv",
            markdown=(
                "# Marcus Chen\n\n"
                "**Senior Machine Learning & Data Platform Engineer**  \n"
                "Email: m.chen@example.com | Phone: +1-555-0192 | LinkedIn: linkedin.com/in/marcus-chen | GitHub: github.com/mchen-eng\n\n"
                "## Professional Summary\n\n"
                "Production ML and distributed systems engineer with 7+ years building high-reliability analytical pipelines, automated evaluation frameworks, and desktop/cloud developer tooling. "
                "Track record of reducing compute costs by 45% while improving end-to-end model calibration and release velocity.\n\n"
                "## Core Competencies\n\n"
                "- **Languages:** Python, Rust, SQL, TypeScript, Bash\n"
                "- **ML & Data:** CatBoost, scikit-learn, PyTorch, DuckDB, Parquet, Statistical Validation\n"
                "- **Infrastructure:** Linux, Docker/Apptainer, GitHub Actions CI/CD, SLURM, Kubernetes\n\n"
                "## Professional Experience\n\n"
                "### Senior Machine Learning Engineer — Meridian Systems (2023 – Present)\n\n"
                "- Architected a containerized feature-extraction and gradient-boosting pipeline processing 2.4M records/day with 99.95% SLA.\n"
                "- Reduced P99 batch latency by 62% by migrating hot parsing loops to Rust extensions.\n"
                "- Led automated regression and schema-drift CI gates, preventing 14 production incidents in Year 1.\n\n"
                "### Data Software Engineer — Horizon Analytics (2020 – 2023)\n\n"
                "- Built reproducible reporting engine exporting synchronized PDF, DOCX, and interactive SVG dashboards for 120+ enterprise analysts.\n"
                "- Mentored 4 junior engineers and instituted blameless incident reviews.\n\n"
                "## Education & Certifications\n\n"
                "- **MSc in Computer Science**, Northbridge University (2020)\n"
                "- **Certified Kubernetes Application Developer (CKAD)** (2023)\n"
            ),
            latex=(
                "\\documentclass[10pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.65in]{geometry}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{enumitem}\n"
                "\\pagestyle{empty}\n\n"
                "\\begin{document}\n"
                "\\begin{center}\n"
                "  {\\LARGE\\bfseries Marcus Chen}\\\\[0.2em]\n"
                "  Senior Machine Learning \\& Data Platform Engineer\\\\\n"
                "  \\texttt{m.chen@example.com} \\quad $|$ \\quad +1-555-0192 \\quad $|$ \\quad \\texttt{github.com/mchen-eng}\n"
                "\\end{center}\n"
                "\\hrule\\vspace{0.6em}\n\n"
                "\\section*{Summary}\n"
                "Production ML and distributed systems engineer with 7+ years building reliable analytical platforms, reducing compute spend by 45\\% while hardening CI quality gates.\n\n"
                "\\section*{Core Skills}\n"
                "\\textbf{Languages:} Python, Rust, SQL, TypeScript, Bash \\quad \\textbf{ML/Infra:} CatBoost, PyTorch, Docker, CI/CD, Linux, Kubernetes.\n\n"
                "\\section*{Experience}\n"
                "\\textbf{Senior Machine Learning Engineer}, Meridian Systems \\hfill 2023--Present\n"
                "\\begin{itemize}[noitemsep,topsep=2pt,leftmargin=1.2em]\n"
                "  \\item Architected containerized feature and GBDT pipeline handling 2.4M records/day at 99.95\\% SLA.\n"
                "  \\item Cut P99 parsing latency by 62\\% using Rust native extensions.\n"
                "  \\item Instituted automated schema-drift CI gates across 18 microservices.\n"
                "\\end{itemize}\n\n"
                "\\textbf{Data Software Engineer}, Horizon Analytics \\hfill 2020--2023\n"
                "\\begin{itemize}[noitemsep,topsep=2pt,leftmargin=1.2em]\n"
                "  \\item Delivered multi-format PDF/DOCX/SVG reporting suite serving 120+ analysts.\n"
                "  \\item Mentored 4 junior engineers and standardized automated release testing.\n"
                "\\end{itemize}\n\n"
                "\\section*{Education}\n"
                "\\textbf{MSc in Computer Science}, Northbridge University \\hfill 2020\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Summary & Skills", "# Professional Summary & Skills\n\nTailored headline summary and ATS keyword skills.\n"),
                    _doc_node("Experience & Projects", "# Experience\n\nQuantified impact bullets (Action + Metric + Outcome).\n"),
                    _doc_node("Education & Certifications", "# Education\n\nDegrees, licenses, and technical credentials.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Role Keyword Checklist", "# Job Description Keywords\n\nTarget role requirements and matching achievements.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="prof_cover_letter",
            name="Professional Cover Letter",
            category=_CAT_PROFESSIONAL,
            subcategory="Correspondence",
            description="Persuasive job application cover letter with formal letterhead, role reference, evidence-backed alignment paragraphs, and closing call to action.",
            tags=["cover letter", "application", "job", "correspondence", "career", "letter"],
            word_style_profile="correspondence",
            markdown=(
                "**Marcus Chen**  \n"
                "42 Oakridge Avenue, Suite 4B | m.chen@example.com | +1-555-0192  \n"
                "**Date:** 15 March 2026\n\n"
                "**Hiring Committee — Computational Platforms**  \n"
                "Apex Research Labs  \n"
                "100 Innovation Drive\n\n"
                "**Re: Application for Principal Bioinformatics Software Engineer (Req. #4821)**\n\n"
                "Dear Hiring Committee,\n\n"
                "I am writing to apply for the Principal Bioinformatics Software Engineer role at Apex Research Labs. "
                "Your team's commitment to reproducible, offline-capable clinical analytics aligns directly with my seven years of experience engineering deterministic data pipelines and calibrated machine learning systems.\n\n"
                "In my current role at Meridian Systems, I architected a containerized analytical platform processing 2.4 million daily records with 99.95% reliability. "
                "By introducing automated schema-drift verification and Rust-accelerated parsers, my team cut processing latency by 62% while eliminating silent data corruption across production releases.\n\n"
                "Beyond technical delivery, I thrive at the intersection of software architecture and scientific rigor—collaborating closely with domain researchers to translate statistical methods into maintainable, well-tested tools.\n\n"
                "Thank you for considering my application. I would welcome the opportunity to discuss how my background in reproducible pipelines and platform reliability can support Apex Research Labs' upcoming clinical roadmap.\n\n"
                "Yours sincerely,\n\n"
                "**Marcus Chen**\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{hyperref}\n"
                "\\setlength{\\parindent}{0pt}\n"
                "\\setlength{\\parskip}{0.8em}\n\n"
                "\\begin{document}\n"
                "{\\Large\\bfseries Marcus Chen}\\\\\n"
                "42 Oakridge Avenue, Suite 4B \\quad $|$ \\quad \\texttt{m.chen@example.com} \\quad $|$ \\quad +1-555-0192\n\n"
                "\\hrule\\vspace{1em}\n\n"
                "15 March 2026\n\n"
                "Hiring Committee --- Computational Platforms\\\\\n"
                "Apex Research Labs\\\\\n"
                "100 Innovation Drive\n\n"
                "\\textbf{Re: Application for Principal Bioinformatics Software Engineer (Req. \\#4821)}\n\n"
                "Dear Hiring Committee,\n\n"
                "I am writing to express my strong interest in the Principal Bioinformatics Software Engineer position at Apex Research Labs. "
                "Your mission to deliver reproducible, clinically rigorous software platforms aligns directly with my seven years of experience building high-reliability analytical systems.\n\n"
                "At Meridian Systems, I designed a containerized ML and data-engineering platform processing 2.4 million records daily while reducing P99 latency by 62\\% through Rust extensions and automated schema-contract tests.\n\n"
                "I would welcome the chance to discuss how my engineering leadership and commitment to scientific reproducibility can contribute to your upcoming release cycle.\n\n"
                "Yours sincerely,\n\n"
                "\\vspace{1.2em}\n"
                "\\textbf{Marcus Chen}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Cover Letter Draft", "# Cover Letter\n\nHeader, opening hook, two evidence paragraphs, and formal closing.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Company & Role Alignment", "# Role Research\n\nMission alignment points and recruiter notes.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="prof_motivation_letter",
            name="Letter of Motivation / Statement of Purpose",
            category=_CAT_PROFESSIONAL,
            subcategory="Fellowships & Admissions",
            description="Structured Letter of Motivation / Statement of Purpose for doctoral admissions, postdoctoral fellowships, and international scholarships.",
            tags=["motivation letter", "statement of purpose", "sop", "scholarship", "fellowship", "admissions"],
            word_style_profile="correspondence",
            markdown=(
                "# Letter of Motivation / Statement of Purpose\n\n"
                "**Applicant:** Jordan A. Rivera  \n"
                "**Target Programme:** International Doctoral Fellowship in Computational Genomics  \n"
                "**Date:** 15 March 2026\n\n"
                "Dear Selection Committee,\n\n"
                "## 1. Intellectual Motivation\n\n"
                "My decision to pursue advanced doctoral research in computational genomics grew out of a concrete clinical bottleneck: diagnostic pipelines calibrated on homogeneous cohorts routinely under-perform when deployed in under-represented populations. "
                "Closing this methodological equity gap requires statistical innovation paired with rigorous open-source software engineering.\n\n"
                "## 2. Academic and Research Preparation\n\n"
                "During my MSc in Applied Mathematics (awarded with Distinction), I developed a calibrated ensemble model for rare-event detection across imbalanced tabular benchmarks, culminating in a first-author conference publication. "
                "Working alongside clinical geneticists taught me to translate biological edge cases into formal mathematical invariants and reproducible test suites.\n\n"
                "## 3. Research Proposal and Programme Fit\n\n"
                "The Faculty's interdisciplinary focus on population-aware structural variation and federated HPC workflows provides the ideal environment for my proposed research. "
                "I am particularly eager to collaborate with laboratories advancing cohort-internal calibration and open benchmark repositories.\n\n"
                "## 4. Long-Term Vision\n\n"
                "Following completion of this fellowship, I aim to lead an open-science research group building equitable, auditable clinical bioinformatics tools that empower local healthcare systems.\n\n"
                "Thank you for your thoughtful consideration of my candidacy.\n\n"
                "Respectfully yours,\n\n"
                "**Jordan A. Rivera**\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{setspace}\n"
                "\\onehalfspacing\n\n"
                "\\title{Statement of Purpose \\& Letter of Motivation}\n"
                "\\author{Jordan A. Rivera\\\\Target Programme: International Doctoral Fellowship in Computational Genomics}\n"
                "\\date{15 March 2026}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "Dear Selection Committee,\n\n"
                "\\section*{Intellectual Motivation}\n"
                "Diagnostic workflows calibrated on narrow reference populations frequently under-perform in diverse clinical cohorts. "
                "I am applying to this fellowship to develop statistically calibrated, reproducible methods that expand genomic equity.\n\n"
                "\\section*{Academic Preparation}\n"
                "My MSc research in Applied Mathematics focused on rare-event ensemble calibration and reproducible container pipelines, producing peer-reviewed open-source software.\n\n"
                "\\section*{Programme Fit and Future Vision}\n"
                "Your institution's leadership in population genomics and sovereign HPC research aligns directly with my goal of leading an independent translational bioinformatics group.\n\n"
                "Thank you for considering my application.\n\n"
                "\\vspace{1em}\n"
                "Respectfully yours,\\\\\n"
                "\\textbf{Jordan A. Rivera}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Motivation & Preparation", "# Motivation & Background\n\nOrigin of research interest and concrete accomplishments.\n"),
                    _doc_node("Programme Fit & Vision", "# Programme Fit\n\nFaculty alignment, proposed questions, and long-term impact.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Prompt & Word Limit Notes", "# Application Prompts\n\nSelection criteria, faculty papers, and word limits.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="prof_open_letter",
            name="Open Letter / Public Press Release",
            category=_CAT_PROFESSIONAL,
            subcategory="Public Communications",
            description="Public open letter or institutional press release with release header, headline, dateline lead, stakeholder quote, signatories block, and media contact.",
            tags=["open letter", "press release", "public statement", "advocacy", "communications", "media"],
            word_style_profile="correspondence",
            markdown=(
                "**FOR IMMEDIATE RELEASE** | **Date:** 15 March 2026  \n"
                "**Media Contact:** communications@example.org | +27-11-555-0140\n\n"
                "# Open Letter: A Shared Commitment to Open, Reproducible Scientific Software\n\n"
                "### Research Consortia Call for FAIR Software Citation, Container Archiving, and Offline Accessibility\n\n"
                "**JOHANNESBURG —** Today, a coalition of computational researchers, research software engineers, and institutional library directors publishes a joint open letter urging academic publishers and funding agencies to recognize verified open-source research software as a first-class scholarly output.\n\n"
                "## Core Principles\n\n"
                "1. **Permanent Citation & Archiving:** Every analytical codebase underlying a peer-reviewed claim should receive a persistent DOI and versioned archive.\n"
                "2. **Equitable Offline Access:** Critical authoring and analytical tools must remain operable without costly proprietary subscriptions or continuous cloud connectivity.\n"
                "3. **Transparent Governance:** Open peer review of computational methods strengthens public trust in clinical and environmental findings.\n\n"
                "> \"Reproducible science cannot rest on opaque, ephemeral scripts. Investing in open research software protects scientific integrity for every institution worldwide.\" — *Prof. Amara Okafor, Coalition Co-Chair*\n\n"
                "## Signatories\n\n"
                "| Name | Title / Role | Institution |\n"
                "| :--- | :--- | :--- |\n"
                "| Prof. Amara Okafor | Chair of Computational Genomics | Northbridge University |\n"
                "| Dr. Elena Vasquez | Research Software Lead | Systems Research Institute |\n"
                "| Dr. Samuel Chen | Director of Open Infrastructure | Meridian Institute |\n\n"
                "***\n\n"
                "**About the Coalition:** The Open Reproducible Science Coalition connects university laboratories and independent engineers dedicated to transparent, sustainable scientific computing.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{Open Letter: A Shared Commitment to Open, Reproducible Scientific Software}\n"
                "\\author{FOR IMMEDIATE RELEASE --- 15 March 2026}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\noindent\\textbf{JOHANNESBURG ---} A coalition of computational researchers and software engineers today issues an open letter urging funders and journals to recognize reproducible research software as a first-class scholarly contribution.\n\n"
                "\\section*{Core Commitments}\n"
                "\\begin{enumerate}\n"
                "  \\item Permanent DOI archiving and citation of analytical software releases.\n"
                "  \\item Equitable, offline-capable tooling free from proprietary lock-in.\n"
                "  \\item Transparent verification of computational benchmarks.\n"
                "\\end{enumerate}\n\n"
                "\\begin{quote}\n"
                "``Investing in open research software protects scientific integrity for every institution worldwide.'' --- \\textit{Prof. Amara Okafor, Co-Chair}\n"
                "\\end{quote}\n\n"
                "\\section*{Founding Signatories}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{tabular}{l l l}\n"
                "    \\toprule\n"
                "    Name & Role & Institution \\\\\n"
                "    \\midrule\n"
                "    Prof. Amara Okafor & Chair of Genomics & Northbridge University \\\\\n"
                "    Dr. Elena Vasquez & Software Lead & Systems Research Institute \\\\\n"
                "    Dr. Samuel Chen & Open Infrastructure & Meridian Institute \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\noindent\\textbf{Media Contact:} \\texttt{communications@example.org}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Statement & Quotes", "# Open Letter / Release\n\nHeadline, dateline, core principles, and executive quotes.\n"),
                    _doc_node("Signatories & Boilerplate", "# Signatories\n\nEndorsing institutions and media contact footer.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Press Distribution List", "# Distribution Notes\n\nEmbargo timing and stakeholder approval log.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="prof_newsletter",
            name="Institutional / Research Newsletter",
            category=_CAT_PROFESSIONAL,
            subcategory="Periodic Publications",
            description="Multi-section newsletter with masthead, editorial note, feature story, quick highlights, upcoming events table, and community spotlight.",
            tags=["newsletter", "bulletin", "digest", "updates", "communications", "editorial"],
            word_style_profile="standard",
            markdown=(
                "# THE MERIDIAN DISPATCH — Quarterly Research & Engineering Newsletter\n\n"
                "**Volume 6, Issue 2** | **Spring 2026** | **Editor:** Priya Nair\n\n"
                "## Editorial Note\n\n"
                "Welcome to our Spring 2026 issue. Over the past quarter, teams across four partner institutions released open benchmark datasets, welcomed six postgraduate fellows, and launched a monthly reproducible-code clinic.\n\n"
                "## Feature Story: Open Tools for Faster Scientific Publishing\n\n"
                "Researchers routinely lose days translating manuscripts between Markdown drafts, LaTeX journal classes, and Word supervisor markups. "
                "Our engineering group's latest unified studio keeps figures, citations, and prose synchronized offline so authors can focus on discovery rather than reformatting.\n\n"
                "## Quick Highlights\n\n"
                "- **New Release:** *FastHarmonize v2.1* cuts cohort runtime by 38% on SLURM clusters.\n"
                "- **Paper Accepted:** Congratulations to Maya Patel and colleagues on their *PLOS* urban ecology study.\n"
                "- **Open Data:** 12 curated benchmark notebooks are now live in the training portal.\n\n"
                "## Upcoming Events & Deadlines\n\n"
                "| Date | Event | Location / Format | Registration |\n"
                "| :---: | :--- | :--- | :--- |\n"
                "| 10 Apr 2026 | Reproducible Workflows Workshop | Hybrid (Room 304 + Stream) | Open |\n"
                "| 28 Apr 2026 | Autumn Grant Seed-Fund Deadline | Online Portal | Internal |\n"
                "| 19 May 2026 | Annual Postgraduate Symposium | Main Auditorium | RSVP by 10 May |\n\n"
                "## Community Spotlight\n\n"
                "Meet **Daniel Mensah**, who maintained our open container registry throughout the semester and mentored twelve new cluster users.\n\n"
                "---\n"
                "*Subscribe or submit news items to newsletter@example.org.*\n"
            ),
            latex=(
                "\\documentclass[10.5pt,a4paper,twocolumn]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.75in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{hyperref}\n\n"
                "\\title{\\textbf{THE MERIDIAN DISPATCH}\\\\\\large Quarterly Research \\& Engineering Newsletter}\n"
                "\\author{Volume 6, Issue 2 \\quad $|$ \\quad Spring 2026}\n"
                "\\date{}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\section*{Editorial Note}\n"
                "Welcome to our Spring 2026 edition celebrating new open-source releases, fellowship arrivals, and community workshops.\n\n"
                "\\section*{Feature Story}\n"
                "Unified offline publishing workflows eliminate manual friction between Markdown drafts, \\LaTeX{} templates, and Word reviews.\n\n"
                "\\section*{Quick Highlights}\n"
                "\\begin{itemize}\n"
                "  \\item \\textbf{Release:} FastHarmonize v2.1 trims cluster wall-clock runtime by 38\\%.\n"
                "  \\item \\textbf{Publication:} Urban pollinator study accepted in PLOS.\n"
                "  \\item \\textbf{Training:} Twelve reproducible notebooks added to the portal.\n"
                "\\end{itemize}\n\n"
                "\\section*{Upcoming Events}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{tabular}{l l}\n"
                "    \\toprule\n"
                "    Date & Event \\\\\n"
                "    \\midrule\n"
                "    10 Apr & Reproducible Workflows Workshop \\\\\n"
                "    28 Apr & Seed-Fund Application Deadline \\\\\n"
                "    19 May & Annual Postgraduate Symposium \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section*{Contact}\n"
                "Submit community updates to \\texttt{newsletter@example.org}.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Editorial & Feature Story", "# Editorial & Feature\n\nMasthead, opening note, and lead article.\n"),
                    _doc_node("Highlights & Events", "# Highlights & Calendar\n\nBrief announcements, events table, and spotlight.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Contributor Submissions", "# Story Queue\n\nIncoming news items for the next issue.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="prof_meeting_memo",
            name="Executive Memorandum & Meeting Minutes",
            category=_CAT_PROFESSIONAL,
            subcategory="Internal Governance",
            description="Structured internal memo and meeting minutes with TO/FROM/DATE/SUBJECT header, Attendance, Decisions Log, and Action Items Register.",
            tags=["memo", "memorandum", "minutes", "meeting", "executive", "action items", "decisions"],
            word_style_profile="correspondence",
            markdown=(
                "# MEMORANDUM & MEETING MINUTES\n\n"
                "| Field | Details |\n"
                "| :--- | :--- |\n"
                "| **TO:** | Research Operations Steering Committee |\n"
                "| **FROM:** | Elena Vasquez, Programme Coordinator |\n"
                "| **DATE:** | 15 March 2026 |\n"
                "| **SUBJECT:** | Q2 Release Readiness, Backup Audit, and Milestone Review |\n"
                "| **ATTENDEES:** | E. Vasquez, M. Chen, A. Okafor, P. Nair (Apologies: S. Chen) |\n\n"
                "## 1. Executive Summary\n\n"
                "The committee reviewed Q1 quality benchmarks, approved the v2.4 release candidate for staging, and assigned owners for the annual backup restoration drill.\n\n"
                "## 2. Key Decisions Log\n\n"
                "| ID | Decision | Rationale | Approved By |\n"
                "| :---: | :--- | :--- | :--- |\n"
                "| D-01 | Freeze v2.4 feature scope on 20 March | Ensure full regression verification prior to rollout | Unanimous |\n"
                "| D-02 | Mandate SHA-256 backup verification weekly | Strengthen disaster-recovery compliance | Unanimous |\n\n"
                "## 3. Action Items Register\n\n"
                "| ID | Action Item | Owner | Due Date | Status |\n"
                "| :---: | :--- | :--- | :---: | :---: |\n"
                "| A-01 | Execute end-to-end backup restore drill in staging | M. Chen | 24 Mar 2026 | In Progress |\n"
                "| A-02 | Finalize v2.4 user manual and release notes | P. Nair | 27 Mar 2026 | Open |\n"
                "| A-03 | Circulate Q2 ethics renewal calendar | A. Okafor | 31 Mar 2026 | Open |\n\n"
                "## 4. Next Meeting\n\n"
                "**Scheduled:** 15 April 2026, 10:00 SAST (Conference Room B / Hybrid).\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.95in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\setlength{\\parindent}{0pt}\n\n"
                "\\begin{document}\n"
                "{\\Large\\bfseries MEMORANDUM \\& MEETING MINUTES}\\\\[0.5em]\n"
                "\\begin{tabular}{@{}l l@{}}\n"
                "  \\textbf{TO:} & Research Operations Steering Committee \\\\\n"
                "  \\textbf{FROM:} & Elena Vasquez, Programme Coordinator \\\\\n"
                "  \\textbf{DATE:} & 15 March 2026 \\\\\n"
                "  \\textbf{SUBJECT:} & Q2 Release Readiness and Milestone Review \\\\\n"
                "  \\textbf{ATTENDEES:} & E. Vasquez, M. Chen, A. Okafor, P. Nair \\\\\n"
                "\\end{tabular}\n\n"
                "\\vspace{0.5em}\\hrule\\vspace{0.8em}\n\n"
                "\\section*{1. Executive Summary}\n"
                "The committee approved the v2.4 release candidate for staging and scheduled the quarterly disaster-recovery restoration drill.\n\n"
                "\\section*{2. Decisions Log}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{tabular}{c l l}\n"
                "    \\toprule\n"
                "    ID & Decision & Status \\\\\n"
                "    \\midrule\n"
                "    D-01 & Freeze v2.4 scope on 20 March & Approved \\\\\n"
                "    D-02 & Weekly SHA-256 backup verification & Approved \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section*{3. Action Items Register}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{tabular}{c l l c c}\n"
                "    \\toprule\n"
                "    ID & Action Item & Owner & Due Date & Status \\\\\n"
                "    \\midrule\n"
                "    A-01 & Run staging backup restore drill & M. Chen & 24 Mar & In Progress \\\\\n"
                "    A-02 & Finalize v2.4 release notes & P. Nair & 27 Mar & Open \\\\\n"
                "    A-03 & Circulate ethics renewal calendar & A. Okafor & 31 Mar & Open \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\noindent\\textbf{Next Meeting:} 15 April 2026, 10:00.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Memo Header & Summary", "# Memorandum\n\nTO/FROM/DATE/SUBJECT block and executive summary.\n"),
                    _doc_node("Decisions & Action Items", "# Decisions & Actions\n\nDecisions log, owners, due dates, and follow-up date.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Pre-Read Agenda Pack", "# Agenda Pack\n\nSupporting metrics and briefing attachments.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="invoice_billing",
            name="Commercial / Research Invoice",
            category=_CAT_PROFESSIONAL,
            subcategory="Billing & Finance",
            description="Clean itemized commercial consulting or research core-facility invoice with invoice number, tax/VAT summary, payment terms, and remittance instructions.",
            tags=["invoice", "billing", "receipt", "finance", "consulting", "tax", "vat", "commercial"],
            word_style_profile="correspondence",
            markdown=(
                "# INVOICE\n\n"
                "**Issuer:** Meridian Scientific Consulting (Pty) Ltd | Tax Reg: 9042-118-774  \n"
                "**Address:** 14 Science Park Drive, Johannesburg, 2001 | `billing@example.org`\n\n"
                "| Invoice Field | Details | Bill To | Details |\n"
                "| :--- | :--- | :--- | :--- |\n"
                "| **Invoice No.** | `INV-2026-0148` | **Client** | Northbridge Genomics Institute |\n"
                "| **Issue Date** | 2026-03-15 | **Attention** | Accounts Payable (PO-88412) |\n"
                "| **Due Date** | 2026-04-14 (Net 30) | **Currency** | USD ($) |\n\n"
                "## Itemized Services\n\n"
                "| Line | Description | Qty | Unit Rate ($) | Amount ($) |\n"
                "| :---: | :--- | :---: | :---: | :---: |\n"
                "| 1 | Pipeline Architecture & Reproducibility Audit | 24 hrs | 140.00 | 3,360.00 |\n"
                "| 2 | Offline Container Hardening & Benchmark Report | 16 hrs | 140.00 | 2,240.00 |\n"
                "| 3 | Team Training Workshop (Half-Day, Remote) | 1 session | 900.00 | 900.00 |\n\n"
                "## Payment Summary\n\n"
                "- **Subtotal:** $6,500.00\n"
                "- **Tax / VAT (15%):** $975.00\n"
                "- **Total Amount Due:** **$7,475.00**\n\n"
                "## Remittance Instructions\n\n"
                "Please reference invoice `INV-2026-0148` on electronic fund transfers. Payment is due within 30 calendar days of issue.\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=0.9in]{geometry}\n"
                "\\usepackage{booktabs}\n"
                "\\setlength{\\parindent}{0pt}\n\n"
                "\\begin{document}\n"
                "{\\LARGE\\bfseries INVOICE} \\hfill {\\large\\texttt{INV-2026-0148}}\\par\\vspace{0.6em}\n"
                "\\textbf{From:} Meridian Scientific Consulting (Pty) Ltd, 14 Science Park Drive\\\\\n"
                "\\textbf{Bill To:} Northbridge Genomics Institute (PO-88412)\\\\\n"
                "\\textbf{Issue Date:} 2026-03-15 \\quad $|$ \\quad \\textbf{Due Date:} 2026-04-14 (Net 30)\n\n"
                "\\vspace{1em}\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{tabular}{c l c r r}\n"
                "    \\toprule\n"
                "    Line & Description & Qty & Rate (USD) & Amount (USD) \\\\\n"
                "    \\midrule\n"
                "    1 & Pipeline Architecture \\& Reproducibility Audit & 24 hrs & 140.00 & 3,360.00 \\\\\n"
                "    2 & Offline Container Hardening \\& Benchmark Report & 16 hrs & 140.00 & 2,240.00 \\\\\n"
                "    3 & Half-Day Team Training Workshop & 1 unit & 900.00 & 900.00 \\\\\n"
                "    \\midrule\n"
                "    & \\multicolumn{3}{r}{Subtotal} & 6,500.00 \\\\\n"
                "    & \\multicolumn{3}{r}{Tax / VAT (15\\%)} & 975.00 \\\\\n"
                "    & \\multicolumn{3}{r}{\\textbf{Total Due}} & \\textbf{7,475.00} \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\textbf{Payment Terms:} Reference \\texttt{INV-2026-0148} on EFT remittance within 30 days.\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Invoice Statement", "# Invoice INV-2026-0148\n\nClient metadata, itemized line items, VAT/tax, and total due.\n"),
                    _doc_node("Remittance & Terms", "# Payment Terms\n\nEFT bank reference instructions and late-fee policy.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Timesheet & PO Archive", "# Supporting Timesheet\n\nLogged billable hours and purchase-order reference.\n"),
                ]),
            ],
        ),
        DocumentTemplate(
            id="reference_letter",
            name="Academic / Professional Reference Letter",
            category=_CAT_PROFESSIONAL,
            subcategory="Recommendations & Endorsements",
            description="Structured letter of recommendation on institutional letterhead format with relationship context, quantified achievements, comparative ranking, and referee verification block.",
            tags=["reference letter", "recommendation", "endorsement", "letter", "fellowship", "faculty", "career"],
            word_style_profile="correspondence",
            markdown=(
                "# Letter of Recommendation\n\n"
                "**Date:** 18 March 2026  \n"
                "**From:** Prof. Amara Okafor, Chair of Computational Sciences, Northbridge University  \n"
                "**To:** Fellowship Selection Committee, International Institute of Bioinformatics  \n"
                "**Re:** Strong Recommendation for Dr. Elena M. Vasquez\n\n"
                "Dear Members of the Selection Committee,\n\n"
                "It is my pleasure to provide my highest recommendation for **Dr. Elena M. Vasquez** for the Senior Postdoctoral Fellowship. "
                "I have supervised and collaborated closely with Dr. Vasquez for four years, during which she ranked in the top 5% of researchers I have mentored over two decades.\n\n"
                "## Research Independence & Technical Impact\n\n"
                "Dr. Vasquez designed and deployed our laboratory's offline multi-caller consensus pipeline, cutting false-discovery rates by 42% while maintaining 93.6% sensitivity across 500+ clinical exomes. "
                "She published three first-author peer-reviewed papers and maintained clean, documented open-source tooling adopted by four partner clinics.\n\n"
                "## Leadership, Mentorship & Integrity\n\n"
                "Beyond technical excellence, she mentored five MSc candidates, led weekly reproducible-code clinics, and upheld rigorous ethical governance standards.\n\n"
                "I endorse Dr. Vasquez without reservation and welcome any follow-up inquiries.\n\n"
                "Sincerely,\n\n"
                "**Prof. Amara Okafor, PhD**  \n"
                "Chair, Department of Computational Sciences | `a.okafor@example.edu` | +27-11-555-0140\n"
            ),
            latex=(
                "\\documentclass[11pt,a4paper]{letter}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\signature{Prof. Amara Okafor, PhD\\\\Chair, Department of Computational Sciences\\\\\\texttt{a.okafor@example.edu}}\n"
                "\\address{Department of Computational Sciences\\\\Northbridge University\\\\Johannesburg, South Africa}\n\n"
                "\\begin{document}\n"
                "\\begin{letter}{Fellowship Selection Committee\\\\International Institute of Bioinformatics}\n"
                "\\opening{Dear Members of the Selection Committee,}\n\n"
                "It is my pleasure to offer my strongest recommendation for Dr. Elena M. Vasquez. "
                "Having supervised her research for four years, I place her in the top 5\\% of postdoctoral researchers I have mentored.\n\n"
                "Dr. Vasquez architected our offline multi-caller variant pipeline, reducing false-discovery rates by 42\\% while sustaining 93.6\\% sensitivity across 500+ clinical samples. "
                "She published three first-author papers, mentored five graduate students, and consistently exemplified scientific rigour and collaborative leadership.\n\n"
                "I endorse her candidacy without reservation and am pleased to provide further details upon request.\n\n"
                "\\closing{Sincerely,}\n"
                "\\end{letter}\n"
                "\\end{document}\n"
            ),
            binder_structure=[
                _folder_node("Manuscript", [
                    _doc_node("Recommendation Letter", "# Letter of Recommendation\n\nRelationship context, quantified achievements, character endorsement, and referee contact.\n"),
                ]),
                _folder_node("Research", [
                    _doc_node("Candidate Achievement Highlights", "# Candidate Fact Sheet\n\nVerified publications, metrics, and fellowship criteria provided by candidate.\n"),
                ]),
            ],
        ),
    ]
    return templates


class TemplateLibrary:
    """Unified BlueprintShelf cross-editor library of 50 original MIT-licensed document templates."""

    CATEGORIES: List[str] = [
        _CAT_ACADEMIC,
        _CAT_TECHNICAL,
        _CAT_FICTION,
        _CAT_NONFICTION,
        _CAT_PROFESSIONAL,
    ]

    _TEMPLATES: List[DocumentTemplate] = _build_document_templates()
    _BY_ID: Dict[str, DocumentTemplate] = {t.id: t for t in _TEMPLATES}
    _VALID_EDITOR_MODES = frozenset({"markdown", "latex", "docx", "word", "scrivener"})

    @classmethod
    def get_all_templates(cls) -> List[DocumentTemplate]:
        """Return all registered document templates in canonical order."""
        return list(cls._TEMPLATES)

    @classmethod
    def get_categories(cls) -> List[str]:
        """Return the ordered list of all 5 template categories."""
        return list(cls.CATEGORIES)

    @classmethod
    def get_by_category(cls, category: str) -> List[DocumentTemplate]:
        """Return all templates belonging to `category` (case-insensitive trimmed match)."""
        if not category or not isinstance(category, str):
            return []
        target = category.strip().lower()
        return [t for t in cls._TEMPLATES if t.category.lower() == target]

    @classmethod
    def search(cls, query: str, category: Optional[str] = None) -> List[DocumentTemplate]:
        """
        Search templates by keyword(s) across id, name, category, subcategory,
        description, and tags, optionally scoped to `category`.
        """
        if category and category.strip() and category.strip().lower() != "all":
            pool = cls.get_by_category(category)
        else:
            pool = list(cls._TEMPLATES)

        q = (query or "").strip().lower()
        if not q:
            return pool

        tokens = [tok for tok in q.split() if tok]
        results: List[DocumentTemplate] = []
        for tmpl in pool:
            haystack = " ".join([
                tmpl.id,
                tmpl.name,
                tmpl.category,
                tmpl.subcategory,
                tmpl.description,
                " ".join(tmpl.tags),
                tmpl.word_style_profile,
            ]).lower()
            if all(tok in haystack for tok in tokens):
                results.append(tmpl)
        return results

    @classmethod
    def get_template(cls, template_id: str) -> Optional[DocumentTemplate]:
        """Look up a single template by its exact canonical ID, or return None."""
        if not template_id or not isinstance(template_id, str):
            return None
        return cls._BY_ID.get(template_id.strip())

    @classmethod
    def render_for_editor(cls, template_id: str, editor_mode: str = "markdown") -> str:
        """
        Render a template for a target editor mode:
          - `"latex"` -> full valid compilable LaTeX document.
          - `"markdown"`, `"docx"`, `"word"`, `"scrivener"` -> clean structured Markdown
            compatible with 5-way sync.
        """
        tmpl = cls.get_template(template_id)
        if tmpl is None:
            raise KeyError(f"Unknown template_id: {template_id!r}")

        mode = (editor_mode or "markdown").strip().lower()
        if mode not in cls._VALID_EDITOR_MODES:
            raise ValueError(
                f"Unsupported editor_mode {editor_mode!r}; expected one of {sorted(cls._VALID_EDITOR_MODES)}"
            )

        if mode == "latex":
            return tmpl.latex
        return tmpl.markdown


# ==============================================================================
# 2. Publication Table Template Gallery (7 Presets)
# ==============================================================================

class TableTemplateGallery:
    """Publication-ready LaTeX and Markdown table templates."""

    TABLE_TEMPLATES: Dict[str, Dict[str, str]] = {
        "booktabs_results": {
            "id": "booktabs_results",
            "name": "Booktabs Results Table",
            "description": "Clean publication-quality empirical results table using booktabs rules without vertical lines.",
            "packages": "booktabs",
            "latex": (
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Empirical Performance Comparison Across Benchmark Configurations}\n"
                "  \\label{tab:booktabs_results}\n"
                "  \\begin{tabular}{l c c c c}\n"
                "    \\toprule\n"
                "    Method & Recall & Precision & $F_1$ Score & Runtime (s) \\\\\n"
                "    \\midrule\n"
                "    Baseline A & 0.842 & 0.781 & 0.810 & 42.3 \\\\\n"
                "    Baseline B & 0.879 & 0.814 & 0.845 & 36.8 \\\\\n"
                "    Proposed Model & \\textbf{0.936} & \\textbf{0.902} & \\textbf{0.919} & \\textbf{19.4} \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n"
            ),
            "markdown": (
                "**Table 1.** Empirical Performance Comparison Across Benchmark Configurations.\n\n"
                "| Method | Recall | Precision | $F_1$ Score | Runtime (s) |\n"
                "| :--- | :---: | :---: | :---: | :---: |\n"
                "| Baseline A | 0.842 | 0.781 | 0.810 | 42.3 |\n"
                "| Baseline B | 0.879 | 0.814 | 0.845 | 36.8 |\n"
                "| **Proposed Model** | **0.936** | **0.902** | **0.919** | **19.4** |\n"
            ),
        },
        "threeparttable_notes": {
            "id": "threeparttable_notes",
            "name": "ThreePartTable with Footnotes",
            "description": "Publication table with width-matched caption and aligned explanatory footnotes via threeparttable.",
            "packages": "booktabs, threeparttable",
            "latex": (
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{threeparttable}\n"
                "    \\caption{Ablation Study with Statistical Significance Annotations}\n"
                "    \\label{tab:threeparttable_notes}\n"
                "    \\begin{tabular}{l c c c}\n"
                "      \\toprule\n"
                "      Variant & AUROC & PR-AUC & Brier Score\\tnote{a} \\\\\n"
                "      \\midrule\n"
                "      Full Pipeline & 0.964 & 0.918 & 0.042 \\\\\n"
                "      Without Calibration & 0.964 & 0.918 & 0.079\\tnote{b} \\\\\n"
                "      Without Consensus Filter & 0.911 & 0.804 & 0.095\\tnote{b} \\\\\n"
                "      \\bottomrule\n"
                "    \\end{tabular}\n"
                "    \\begin{tablenotes}[flushleft]\n"
                "      \\footnotesize\n"
                "      \\item[a] Lower Brier score indicates superior probability calibration.\n"
                "      \\item[b] Statistically significant degradation relative to Full Pipeline ($p < 0.001$, paired bootstrap).\n"
                "    \\end{tablenotes}\n"
                "  \\end{threeparttable}\n"
                "\\end{table}\n"
            ),
            "markdown": (
                "**Table 2.** Ablation Study with Statistical Significance Annotations.\n\n"
                "| Variant | AUROC | PR-AUC | Brier Score^a^ |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Full Pipeline | 0.964 | 0.918 | 0.042 |\n"
                "| Without Calibration | 0.964 | 0.918 | 0.079^b^ |\n"
                "| Without Consensus Filter | 0.911 | 0.804 | 0.095^b^ |\n\n"
                "*Notes:* ^a^Lower Brier score indicates better calibration. ^b^Significant degradation vs. Full Pipeline ($p < 0.001$).\n"
            ),
        },
        "longtable_multipage": {
            "id": "longtable_multipage",
            "name": "Multi-Page Longtable",
            "description": "Automatically page-breaking longtable with repeating headers and continuation footers for extended appendices.",
            "packages": "booktabs, longtable",
            "latex": (
                "\\begin{longtable}{l c c l}\n"
                "  \\caption{Multi-Page Parameter and Cohort Summary Table}\n"
                "  \\label{tab:longtable_multipage} \\\\\n"
                "  \\toprule\n"
                "  Identifier & Category & Value & Status \\\\\n"
                "  \\midrule\n"
                "  \\endfirsthead\n"
                "  \\multicolumn{4}{l}{\\textit{Continued from previous page}} \\\\\n"
                "  \\toprule\n"
                "  Identifier & Category & Value & Status \\\\\n"
                "  \\midrule\n"
                "  \\endhead\n"
                "  \\midrule\n"
                "  \\multicolumn{4}{r}{\\textit{Continued on next page}} \\\\\n"
                "  \\endfoot\n"
                "  \\bottomrule\n"
                "  \\endlastfoot\n"
                "  ITEM-001 & Cohort A & 0.941 & Verified \\\\\n"
                "  ITEM-002 & Cohort A & 0.928 & Verified \\\\\n"
                "  ITEM-003 & Cohort B & 0.915 & Verified \\\\\n"
                "  ITEM-004 & Cohort B & 0.903 & Under Review \\\\\n"
                "\\end{longtable}\n"
            ),
            "markdown": (
                "**Table 3.** Multi-Page Parameter and Cohort Summary Table.\n\n"
                "| Identifier | Category | Value | Status |\n"
                "| :--- | :---: | :---: | :--- |\n"
                "| ITEM-001 | Cohort A | 0.941 | Verified |\n"
                "| ITEM-002 | Cohort A | 0.928 | Verified |\n"
                "| ITEM-003 | Cohort B | 0.915 | Verified |\n"
                "| ITEM-004 | Cohort B | 0.903 | Under Review |\n"
            ),
        },
        "tabularx_fullwidth": {
            "id": "tabularx_fullwidth",
            "name": "Full-Width Auto-Wrapping Table (tabularx)",
            "description": "Text-width spanning table using X columns to wrap long descriptions cleanly without overfull hbox warnings.",
            "packages": "booktabs, tabularx",
            "latex": (
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Architectural Components and Design Responsibilities}\n"
                "  \\label{tab:tabularx_fullwidth}\n"
                "  \\begin{tabularx}{\\textwidth}{l X X c}\n"
                "    \\toprule\n"
                "    Module & Primary Responsibility & Key Invariant & Version \\\\\n"
                "    \\midrule\n"
                "    Ingestion Layer & Parses and validates input streams against strict schemas. & Fail-closed on malformed records. & 2.4 \\\\\n"
                "    Consensus Engine & Clusters overlapping candidates via reciprocal overlap. & Order-independent deterministic output. & 2.4 \\\\\n"
                "    Audit Reporter & Generates SHA-256 verified provenance ledgers. & Strictly read-only on source data. & 2.4 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n"
            ),
            "markdown": (
                "**Table 4.** Architectural Components and Design Responsibilities.\n\n"
                "| Module | Primary Responsibility | Key Invariant | Version |\n"
                "| :--- | :--- | :--- | :---: |\n"
                "| Ingestion Layer | Parses and validates input streams against strict schemas. | Fail-closed on malformed records. | 2.4 |\n"
                "| Consensus Engine | Clusters overlapping candidates via reciprocal overlap. | Order-independent deterministic output. | 2.4 |\n"
                "| Audit Reporter | Generates SHA-256 verified provenance ledgers. | Strictly read-only on source data. | 2.4 |\n"
            ),
        },
        "sidewaystable_landscape": {
            "id": "sidewaystable_landscape",
            "name": "Landscape Sideways Table",
            "description": "Full-page 90-degree rotated landscape table using the rotating package for wide multi-metric benchmarks.",
            "packages": "booktabs, rotating",
            "latex": (
                "\\begin{sidewaystable}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Comprehensive Multi-Site Benchmark Matrix Across Seven Performance Dimensions}\n"
                "  \\label{tab:sidewaystable_landscape}\n"
                "  \\begin{tabular}{l c c c c c c c}\n"
                "    \\toprule\n"
                "    Site / Cohort & $N$ & Recall & Precision & $F_1$ & AUROC & ECE (\\%) & Runtime (min) \\\\\n"
                "    \\midrule\n"
                "    Site Alpha & 180 & 0.941 & 0.912 & 0.926 & 0.972 & 1.4 & 12.1 \\\\\n"
                "    Site Beta & 240 & 0.928 & 0.895 & 0.911 & 0.961 & 1.8 & 15.8 \\\\\n"
                "    Site Gamma & 310 & 0.935 & 0.904 & 0.919 & 0.968 & 1.6 & 20.4 \\\\\n"
                "    \\midrule\n"
                "    Pooled Summary & 730 & 0.934 & 0.903 & 0.918 & 0.967 & 1.6 & 48.3 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{sidewaystable}\n"
            ),
            "markdown": (
                "**Table 5 (Landscape).** Comprehensive Multi-Site Benchmark Matrix Across Seven Performance Dimensions.\n\n"
                "| Site / Cohort | $N$ | Recall | Precision | $F_1$ | AUROC | ECE (%) | Runtime (min) |\n"
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |\n"
                "| Site Alpha | 180 | 0.941 | 0.912 | 0.926 | 0.972 | 1.4 | 12.1 |\n"
                "| Site Beta | 240 | 0.928 | 0.895 | 0.911 | 0.961 | 1.8 | 15.8 |\n"
                "| Site Gamma | 310 | 0.935 | 0.904 | 0.919 | 0.968 | 1.6 | 20.4 |\n"
                "| **Pooled Summary** | **730** | **0.934** | **0.903** | **0.918** | **0.967** | **1.6** | **48.3** |\n"
            ),
        },
        "clinical_table1": {
            "id": "clinical_table1",
            "name": "Clinical Cohort Baseline Table 1",
            "description": "Epidemiology / clinical trial Table 1 comparing demographic and baseline characteristics across study arms with p-values.",
            "packages": "booktabs, threeparttable",
            "latex": (
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\begin{threeparttable}\n"
                "    \\caption{Baseline Demographic and Clinical Characteristics of the Study Cohort}\n"
                "    \\label{tab:clinical_table1}\n"
                "    \\begin{tabular}{l c c c}\n"
                "      \\toprule\n"
                "      Characteristic & Intervention ($n = 120$) & Control ($n = 124$) & $p$-value\\tnote{a} \\\\\n"
                "      \\midrule\n"
                "      Age, years, mean (SD) & 42.6 (11.4) & 43.1 (10.9) & 0.72 \\\\\n"
                "      Female sex, $n$ (\\%) & 64 (53.3) & 65 (52.4) & 0.89 \\\\\n"
                "      BMI, kg/m\\textsuperscript{2}, median (IQR) & 24.8 (22.1--27.9) & 25.1 (22.4--28.2) & 0.61 \\\\\n"
                "      Baseline severity score, mean (SD) & 18.4 (4.2) & 18.1 (4.5) & 0.59 \\\\\n"
                "      Prior therapy exposure, $n$ (\\%) & 31 (25.8) & 34 (27.4) & 0.78 \\\\\n"
                "      \\bottomrule\n"
                "    \\end{tabular}\n"
                "    \\begin{tablenotes}[flushleft]\n"
                "      \\footnotesize\n"
                "      \\item[a] Continuous variables compared via Welch's $t$-test or Mann--Whitney $U$ test; categorical variables via Fisher's exact test.\n"
                "    \\end{tablenotes}\n"
                "  \\end{threeparttable}\n"
                "\\end{table}\n"
            ),
            "markdown": (
                "**Table 1.** Baseline Demographic and Clinical Characteristics of the Study Cohort.\n\n"
                "| Characteristic | Intervention ($n = 120$) | Control ($n = 124$) | $p$-value^a^ |\n"
                "| :--- | :---: | :---: | :---: |\n"
                "| Age, years, mean (SD) | 42.6 (11.4) | 43.1 (10.9) | 0.72 |\n"
                "| Female sex, $n$ (%) | 64 (53.3) | 65 (52.4) | 0.89 |\n"
                "| BMI, kg/m^2^, median (IQR) | 24.8 (22.1–27.9) | 25.1 (22.4–28.2) | 0.61 |\n"
                "| Baseline severity score, mean (SD) | 18.4 (4.2) | 18.1 (4.5) | 0.59 |\n"
                "| Prior therapy exposure, $n$ (%) | 31 (25.8) | 34 (27.4) | 0.78 |\n\n"
                "*Notes:* ^a^Welch's $t$-test or Mann–Whitney $U$ for continuous measures; Fisher's exact test for counts.\n"
            ),
        },
        "comparison_matrix": {
            "id": "comparison_matrix",
            "name": "Multi-Method Feature Comparison Matrix",
            "description": "Structured literature or software capability matrix comparing methods across qualitative and quantitative criteria.",
            "packages": "booktabs, tabularx",
            "latex": (
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Feature and Capability Comparison Matrix Across Evaluated Tools}\n"
                "  \\label{tab:comparison_matrix}\n"
                "  \\begin{tabularx}{\\textwidth}{l c c c X}\n"
                "    \\toprule\n"
                "    Platform / Method & Offline Mode & Open License & Multi-Format & Primary Advantage \\\\\n"
                "    \\midrule\n"
                "    Tool Alpha & No & Proprietary & Partial & Real-time cloud collaboration \\\\\n"
                "    Tool Beta & Yes & MIT & Markdown Only & Lightweight local plain-text vault \\\\\n"
                "    Multi-Writer & Yes & MIT & Full (5-Way) & Air-gapped Markdown, \\LaTeX{}, DOCX, and Scrivener sync \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabularx}\n"
                "\\end{table}\n"
            ),
            "markdown": (
                "**Table 6.** Feature and Capability Comparison Matrix Across Evaluated Tools.\n\n"
                "| Platform / Method | Offline Mode | Open License | Multi-Format | Primary Advantage |\n"
                "| :--- | :---: | :---: | :---: | :--- |\n"
                "| Tool Alpha | No | Proprietary | Partial | Real-time cloud collaboration |\n"
                "| Tool Beta | Yes | MIT | Markdown Only | Lightweight local plain-text vault |\n"
                "| **Multi-Writer** | **Yes** | **MIT** | **Full (5-Way)** | Air-gapped Markdown, LaTeX, DOCX, and Scrivener sync |\n"
            ),
        },
    }

    @classmethod
    def get_all(cls) -> List[Dict[str, str]]:
        """Return all 7 publication table templates as a list of dicts."""
        return [dict(v) for v in cls.TABLE_TEMPLATES.values()]

    @classmethod
    def get_template(cls, template_id: str, fmt: str = "latex") -> str:
        """Return the LaTeX or Markdown snippet for `template_id`."""
        tid = (template_id or "").strip()
        if tid not in cls.TABLE_TEMPLATES:
            raise KeyError(f"Unknown table template_id: {template_id!r}")
        entry = cls.TABLE_TEMPLATES[tid]
        norm_fmt = (fmt or "latex").strip().lower()
        if norm_fmt in ("latex", "tex"):
            return entry["latex"]
        if norm_fmt in ("markdown", "md", "docx", "word", "scrivener"):
            return entry["markdown"]
        raise ValueError(f"Unsupported table template format {fmt!r}; expected 'latex' or 'markdown'")


# ==============================================================================
# 3. Publication Figure Template Gallery (7 Presets)
# ==============================================================================

class FigureTemplateGallery:
    """Publication-ready LaTeX and Markdown figure templates."""

    FIGURE_TEMPLATES: Dict[str, Dict[str, str]] = {
        "single_figure": {
            "id": "single_figure",
            "name": "Single Publication Figure",
            "description": "Centered single-column figure with caption, cross-reference label, and proportional linewidth scaling.",
            "packages": "graphicx",
            "latex": (
                "\\begin{figure}[htbp]\n"
                "  \\centering\n"
                "  \\includegraphics[width=0.80\\linewidth]{figures/figure_01.pdf}\n"
                "  \\caption{Primary empirical benchmark distribution across experimental conditions.}\n"
                "  \\label{fig:single_figure}\n"
                "\\end{figure}\n"
            ),
            "markdown": (
                "![Primary empirical benchmark distribution across experimental conditions.](figures/figure_01.pdf){#fig:single_figure width=0.80\\linewidth}\n"
            ),
        },
        "subfigures_1x2": {
            "id": "subfigures_1x2",
            "name": "1×2 Side-by-Side Subfigures",
            "description": "Two side-by-side panels (a) and (b) using subcaption with independent sublabels and shared main caption.",
            "packages": "graphicx, subcaption",
            "latex": (
                "\\begin{figure}[htbp]\n"
                "  \\centering\n"
                "  \\begin{subfigure}[b]{0.48\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_a.pdf}\n"
                "    \\caption{Precision--Recall curve.}\n"
                "    \\label{fig:sub_1x2_a}\n"
                "  \\end{subfigure}\\hfill\n"
                "  \\begin{subfigure}[b]{0.48\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_b.pdf}\n"
                "    \\caption{Calibration reliability diagram.}\n"
                "    \\label{fig:sub_1x2_b}\n"
                "  \\end{subfigure}\n"
                "  \\caption{Side-by-side model evaluation: (a) Precision--Recall trade-off and (b) probability calibration.}\n"
                "  \\label{fig:subfigures_1x2}\n"
                "\\end{figure}\n"
            ),
            "markdown": (
                "![Panel A: Precision–Recall curve.](figures/panel_a.pdf){#fig:sub_1x2_a width=48%} "
                "![Panel B: Calibration reliability diagram.](figures/panel_b.pdf){#fig:sub_1x2_b width=48%}\n\n"
                "*Figure (1×2).* Side-by-side model evaluation: (a) Precision–Recall trade-off and (b) probability calibration.\n"
            ),
        },
        "subfigures_1x3": {
            "id": "subfigures_1x3",
            "name": "1×3 Three-Panel Strip Subfigures",
            "description": "Three horizontal panels (a), (b), (c) evenly spaced across textwidth using subcaption.",
            "packages": "graphicx, subcaption",
            "latex": (
                "\\begin{figure}[htbp]\n"
                "  \\centering\n"
                "  \\begin{subfigure}[b]{0.31\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_a.pdf}\n"
                "    \\caption{Cohort A.}\n"
                "    \\label{fig:sub_1x3_a}\n"
                "  \\end{subfigure}\\hfill\n"
                "  \\begin{subfigure}[b]{0.31\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_b.pdf}\n"
                "    \\caption{Cohort B.}\n"
                "    \\label{fig:sub_1x3_b}\n"
                "  \\end{subfigure}\\hfill\n"
                "  \\begin{subfigure}[b]{0.31\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_c.pdf}\n"
                "    \\caption{Cohort C.}\n"
                "    \\label{fig:sub_1x3_c}\n"
                "  \\end{subfigure}\n"
                "  \\caption{Three-cohort comparison across (a) Cohort A, (b) Cohort B, and (c) Cohort C.}\n"
                "  \\label{fig:subfigures_1x3}\n"
                "\\end{figure}\n"
            ),
            "markdown": (
                "![Panel A: Cohort A.](figures/panel_a.pdf){#fig:sub_1x3_a width=31%} "
                "![Panel B: Cohort B.](figures/panel_b.pdf){#fig:sub_1x3_b width=31%} "
                "![Panel C: Cohort C.](figures/panel_c.pdf){#fig:sub_1x3_c width=31%}\n\n"
                "*Figure (1×3).* Three-cohort comparison across (a) Cohort A, (b) Cohort B, and (c) Cohort C.\n"
            ),
        },
        "subfigures_2x2": {
            "id": "subfigures_2x2",
            "name": "2×2 Four-Panel Grid Subfigures",
            "description": "Four-panel A/B/C/D composite grid using subcaption for multi-modal scientific summaries.",
            "packages": "graphicx, subcaption",
            "latex": (
                "\\begin{figure}[htbp]\n"
                "  \\centering\n"
                "  \\begin{subfigure}[b]{0.48\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_a.pdf}\n"
                "    \\caption{Volcano plot.}\n"
                "    \\label{fig:sub_2x2_a}\n"
                "  \\end{subfigure}\\hfill\n"
                "  \\begin{subfigure}[b]{0.48\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_b.pdf}\n"
                "    \\caption{ROC / PR curves.}\n"
                "    \\label{fig:sub_2x2_b}\n"
                "  \\end{subfigure}\n"
                "  \\par\\medskip\n"
                "  \\begin{subfigure}[b]{0.48\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_c.pdf}\n"
                "    \\caption{Survival curves.}\n"
                "    \\label{fig:sub_2x2_c}\n"
                "  \\end{subfigure}\\hfill\n"
                "  \\begin{subfigure}[b]{0.48\\textwidth}\n"
                "    \\centering\n"
                "    \\includegraphics[width=\\linewidth]{figures/panel_d.pdf}\n"
                "    \\caption{Correlation heatmap.}\n"
                "    \\label{fig:sub_2x2_d}\n"
                "  \\end{subfigure}\n"
                "  \\caption{Four-panel composite analysis showing (a) differential effects, (b) classification performance, (c) survival stratification, and (d) feature correlation.}\n"
                "  \\label{fig:subfigures_2x2}\n"
                "\\end{figure}\n"
            ),
            "markdown": (
                "![Panel A: Volcano plot.](figures/panel_a.pdf){#fig:sub_2x2_a width=48%} "
                "![Panel B: ROC / PR curves.](figures/panel_b.pdf){#fig:sub_2x2_b width=48%}\n\n"
                "![Panel C: Survival curves.](figures/panel_c.pdf){#fig:sub_2x2_c width=48%} "
                "![Panel D: Correlation heatmap.](figures/panel_d.pdf){#fig:sub_2x2_d width=48%}\n\n"
                "*Figure (2×2).* Four-panel composite analysis across differential effects, classification, survival, and correlation.\n"
            ),
        },
        "figure_star_twocol": {
            "id": "figure_star_twocol",
            "name": "Two-Column Spanning Figure (figure*)",
            "description": "Full-width top-of-page figure* environment for IEEE, ACM, and two-column journal layouts.",
            "packages": "graphicx",
            "latex": (
                "\\begin{figure*}[t]\n"
                "  \\centering\n"
                "  \\includegraphics[width=0.95\\textwidth]{figures/wide_architecture.pdf}\n"
                "  \\caption{End-to-end system architecture spanning both columns in two-column journal layout.}\n"
                "  \\label{fig:figure_star_twocol}\n"
                "\\end{figure*}\n"
            ),
            "markdown": (
                "![End-to-end system architecture spanning full page width.](figures/wide_architecture.pdf){#fig:figure_star_twocol width=0.95\\textwidth}\n"
            ),
        },
        "wrapfigure_inset": {
            "id": "wrapfigure_inset",
            "name": "Text-Wrapped Inset Figure (wrapfigure)",
            "description": "Right-aligned text-wrapped inset figure using wrapfig for compact technical manuals and policy briefs.",
            "packages": "graphicx, wrapfig",
            "latex": (
                "\\begin{wrapfigure}{r}{0.42\\textwidth}\n"
                "  \\centering\n"
                "  \\includegraphics[width=0.40\\textwidth]{figures/inset_diagram.pdf}\n"
                "  \\caption{Compact schematic inset wrapped alongside body prose.}\n"
                "  \\label{fig:wrapfigure_inset}\n"
                "\\end{wrapfigure}\n"
            ),
            "markdown": (
                "![Compact schematic inset wrapped alongside body prose.](figures/inset_diagram.pdf){#fig:wrapfigure_inset width=0.40\\textwidth}\n"
            ),
        },
        "sidewaysfigure_landscape": {
            "id": "sidewaysfigure_landscape",
            "name": "Full-Page Landscape Sideways Figure",
            "description": "Rotated full-page landscape figure via rotating package for wide heatmaps, phylogenies, or workflow DAGs.",
            "packages": "graphicx, rotating",
            "latex": (
                "\\begin{sidewaysfigure}[p]\n"
                "  \\centering\n"
                "  \\includegraphics[width=0.92\\textheight,keepaspectratio]{figures/landscape_dag.pdf}\n"
                "  \\caption{Full-page landscape workflow topology and cross-stage data lineage diagram.}\n"
                "  \\label{fig:sidewaysfigure_landscape}\n"
                "\\end{sidewaysfigure}\n"
            ),
            "markdown": (
                "![Full-page landscape workflow topology and cross-stage data lineage diagram.](figures/landscape_dag.pdf){#fig:sidewaysfigure_landscape width=0.95\\textwidth}\n"
            ),
        },
    }

    @classmethod
    def get_all(cls) -> List[Dict[str, str]]:
        """Return all 7 publication figure templates as a list of dicts."""
        return [dict(v) for v in cls.FIGURE_TEMPLATES.values()]

    @classmethod
    def get_template(cls, template_id: str, fmt: str = "latex") -> str:
        """Return the LaTeX or Markdown snippet for `template_id`."""
        tid = (template_id or "").strip()
        if tid not in cls.FIGURE_TEMPLATES:
            raise KeyError(f"Unknown figure template_id: {template_id!r}")
        entry = cls.FIGURE_TEMPLATES[tid]
        norm_fmt = (fmt or "latex").strip().lower()
        if norm_fmt in ("latex", "tex"):
            return entry["latex"]
        if norm_fmt in ("markdown", "md", "docx", "word", "scrivener"):
            return entry["markdown"]
        raise ValueError(f"Unsupported figure template format {fmt!r}; expected 'latex' or 'markdown'")


__all__ = [
    "DocumentTemplate",
    "TemplateLibrary",
    "TableTemplateGallery",
    "FigureTemplateGallery",
]
