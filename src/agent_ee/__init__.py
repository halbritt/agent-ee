"""Circuit design, native KiCad board generation and verification."""

__version__ = "0.2.0rc1"


def __getattr__(name):
    if name.startswith("acquisition_"):
        sub = name[len("acquisition_"):]
        import importlib
        try:
            mod = importlib.import_module(f".acquisition.{sub}", __name__)
            return mod
        except ModuleNotFoundError:
            pass
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
