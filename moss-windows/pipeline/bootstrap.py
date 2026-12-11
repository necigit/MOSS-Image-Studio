import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline/vendor/ComfyUI'))
import comfy.options
comfy.options.enable_args_parsing()
original_argv = sys.argv
sys.argv = [sys.argv[0], '--disable-pinned-memory', *(['--cpu'] if os.getenv('MOSS_CPU') else [])]
import comfy.cli_args
sys.argv = original_argv
comfy.options.enable_args_parsing(False)
spec = importlib.util.spec_from_file_location('moss_native', ROOT / 'upstream/MOSS-Image/comfyui/moss-image/__init__.py', submodule_search_locations=[str(ROOT / 'upstream/MOSS-Image/comfyui/moss-image')])
moss_native = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = moss_native
spec.loader.exec_module(moss_native)
