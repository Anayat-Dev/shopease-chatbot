from importlib.metadata import version

for pkg in ["fastapi", "uvicorn", "pydantic", "scikit-learn", "scipy", "numpy", "nltk"]:
    print(f'    "{pkg}=={version(pkg)}",')