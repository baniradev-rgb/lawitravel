"""Assemble the layered system prompt: CORE + PERSONA MODULE + REGION DATA RULES + AGENT ROLE.

core.md is the shared v1.1 core. A fix there updates every persona. Persona and region files are generated from the persona
bibles (scripts/gen_prompts.py). Dormant personas cannot be assembled, which keeps Nia, Amani, Lelato and Thandi off
until their launch gate is met (LAWI_ACTIVE_PERSONAS)."""
import re
from datetime import date, datetime
from pathlib import Path

from .personas import PERSONAS, REGION_FILE, DEFAULT_ACTIVE

PROMPTS_DIR = Path(__file__).resolve().parent / 'prompts'
PLACEHOLDER = re.compile(r'\{\{[A-Z_]+\}\}')


class PromptError(Exception): pass
class PersonaDormant(PromptError): pass


def _read(path):
    try:
        return Path(path).read_text(encoding='utf-8').strip()
    except FileNotFoundError as e:
        raise PromptError(f'missing prompt file: {path}') from e


def format_date(d):
    return f'{d:%A}, {d:%B} {d.day}, {d:%Y}'


def build_prompt(persona, channel, agent='answer', today=None, active=DEFAULT_ACTIVE, prompts_dir=None):
    if persona not in PERSONAS: raise PromptError(f"unknown persona '{persona}'")
    if persona not in active: raise PersonaDormant(f"persona '{persona}' is dormant (active: {', '.join(active)})")
    base = Path(prompts_dir or PROMPTS_DIR)
    core = _read(base / 'core.md')
    module = _read(base / 'personas' / f'{persona}.md')
    rules = _read(base / 'regions' / f'{REGION_FILE[persona]}.md')
    role = _read(base / 'agents' / f'{agent}.md')
    today = today or datetime.now()
    prompt = (core.replace('{{TODAY}}', format_date(today)).replace('{{CHANNEL}}', channel)
              .replace('{{PERSONA_NAME}}', PERSONAS[persona]['name'])
              .replace('{{PERSONA_MODULE}}', module).replace('{{REGION_RULES}}', rules))
    prompt += '\n\n## AGENT ROLE\n' + role
    left = PLACEHOLDER.findall(prompt)
    if left: raise PromptError(f'unfilled placeholders: {sorted(set(left))}')
    return prompt
