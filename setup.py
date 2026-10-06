from setuptools import setup, find_packages

setup(
    name="multi-writer",
    version="1.0.0",
    description="Offline Academic and Creative Writing Studio (Overleaf, Scrivener, Markdown, DOCX, Zotero, Mendeley, Plottr)",
    author="Yonatan Ariel Wolberg",
    packages=find_packages(),
    python_requires=">=3.9",
    install_requires=[
        "PyQt6",
        "python-docx",
        "pybtex",
        "markdown",
    ],
    extras_require={
        "full": [
            "PyQt6-WebEngine",
            "plotly",
            "pandas",
            "language_tool_python",
            "spacy",
            "google-antigravity",
        ]
    },
    entry_points={
        "console_scripts": [
            "multi-writer=multi_writer.app:main",
        ],
    },
)
