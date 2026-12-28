"""Verify a prompt workbench bundle without running models or importing its code."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path


def read_variant(manifest_path: Path, variant_id: str) -> tuple[bytes, dict]:
    manifest_path = manifest_path.resolve()
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw.decode('utf-8'))
    if not isinstance(manifest, dict) or manifest.get('format') != 'alan-variant-bundle-v1':
        raise ValueError('Unsupported variant manifest')
    if not isinstance(manifest.get('validation'), dict) or manifest['validation'].get('ok') is not True:
        raise ValueError('Variant source did not pass validation')

    def verified(entry):
        if not isinstance(entry, dict) or not isinstance(entry.get('file'), str):
            raise ValueError('Missing bundle file entry')
        relative = Path(entry['file'])
        path = (manifest_path.parent / relative).resolve()
        if relative.is_absolute() or not path.is_relative_to(manifest_path.parent):
            raise ValueError('Bundle file must stay inside its directory')
        data = path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if actual != entry.get('sha256'):
            raise ValueError(f'Bundle checksum mismatch: {relative.name}')
        return data

    verified(manifest.get('source'))
    baseline = manifest.get('baseline')
    verified(baseline)
    variants = manifest.get('variants')
    if not isinstance(variants, list):
        raise ValueError('Missing variant list')
    candidates = [v for v in [baseline] + variants if isinstance(v, dict) and v.get('id') == variant_id]
    if len(candidates) != 1:
        raise ValueError('Choose exactly one existing variant ID')
    entry = candidates[0]
    prompt = verified(entry)
    if not prompt.decode('utf-8').strip() or b'\r' in prompt:
        raise ValueError('Variant prompt must be non-empty UTF-8 LF text')
    receipt = {'format': 'alan-variant-input-v1', 'manifest_sha256': hashlib.sha256(raw).hexdigest(),
               'variant_id': variant_id, 'prompt_sha256': entry['sha256'],
               'source_sha256': manifest['source']['sha256'], 'baseline_sha256': baseline['sha256'],
               'variant': entry}
    return prompt, receipt
