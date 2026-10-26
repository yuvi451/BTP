"""Folders of modules found by file name: approaches, cuts and schemes. Modules whose name starts with "_" are ignored."""
import importlib
import pkgutil
import sys


def available(package, exclude=()):
    """Names of the modules in the package `package` (its __name__)."""
    path = sys.modules[package].__path__
    return sorted(m.name for m in pkgutil.iter_modules(path) if not m.name.startswith("_") and m.name not in exclude)


def load(package, name, function, exclude=()):
    """Import package.name and check it defines `function`."""
    folder = package.replace(".", "/")
    have = available(package, exclude)
    if name not in have:
        raise KeyError(f"no module '{name}' in {folder} (have: {', '.join(have)})")
    module = importlib.import_module(f"{package}.{name}")
    if not callable(getattr(module, function, None)):
        raise TypeError(f"{folder}/{name}.py must define {function}()")
    return module


def with_defaults(module, overrides, label):
    """The module's DEFAULTS updated with `overrides`; an unknown key is an error."""
    params = dict(getattr(module, "DEFAULTS", {}))
    unknown = set(overrides or {}) - set(params)
    if unknown:
        raise KeyError(f"{label}: unknown parameter(s) {sorted(unknown)}; it takes {sorted(params)}")
    params.update(overrides or {})
    return params
