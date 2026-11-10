from setuptools import setup, find_packages

setup(
    name="multiwriter",
    version="0.1.0",
    description="Dual-Engine Academic Authoring & Formatting Framework: 100% Typographic Parity between LaTeX PDF and Native Microsoft Word (DOCX)",
    author="Yonatan Ariel Wolberg",
    packages=find_packages(),
    install_requires=[
        "python-docx>=0.8.11",
        "pypdf>=3.0.0",
        "Pillow>=8.0.0",
    ],
    entry_points={
        "console_scripts": [
            "multiwriter=multiwriter.cli:main",
        ],
    },
)
