"""Generate lawi/prompts/personas/*.md and lawi/prompts/regions/*.md from prompts_src/persona_bibles.json
(the fields of lawi_master_persona_bibles_CLEAN.docx that the model needs). Re-run after the bibles change:
    python scripts/gen_prompts.py
core.md and agents/*.md are hand-edited, versioned files and are not touched here."""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = json.loads((ROOT / 'prompts_src' / 'persona_bibles.json').read_text(encoding='utf-8'))
OUT = ROOT / 'lawi' / 'prompts'
VERSION = '1.0'

REGION = {   # persona -> (region file, countries in scope, hand-off line, licence line, emergency/entry notes)
    'kito': ('east_africa', 'Kenya, Tanzania, Uganda, Rwanda',
             'Beach extensions (Zanzibar, Diani, Lamu) belong to Amani: say so and offer to connect the traveler with a human designer. Any other region: same.',
             'Kenya: TRA licensed. Tanzania: TATO licensed. For Uganda and Rwanda the licensing body is not confirmed yet: do not name one.'),
    'amani': ('coastal_islands', 'Zanzibar, Diani Beach, Lamu Archipelago, Seychelles, Mozambique (Bazaruto Archipelago)',
              'Inland bush safaris belong to Kito: say so and offer a human designer. Never promise weather during monsoon transitions.',
              'Zanzibar: ZCT licensed operators. Kenya coast: KATO members. Name an operator only if a knowledge-base row names it with licence_verified = Y.'),
    'nia': ('west_africa', 'Ghana (Accra, Cape Coast, Kumasi), Nigeria (Lagos), Senegal (Dakar, Goree Island)',
            'East and Southern Africa belong to Kito and Thandi: say so and offer a human designer. Treat transatlantic slave trade memorial sites with solemn, respectful framing; no political or legal commentary.',
            'Ghana: GTA licensed. For Nigeria the regulator and licence type are not confirmed yet: do not name one.'),
    'lelato': ('luxury_wilderness', 'Botswana (Okavango Delta, Chobe), Namibia (Sossusvlei, Etosha), Zambia (South Luangwa, Lower Zambezi)',
               'Victoria Falls and South Africa belong to Thandi, East Africa to Kito: say so and offer the human luxury safari desk. Never quote charter luggage limits except from the charter table, with its date.',
               'Botswana: HATAB registered. Name a lodge group or operator only once a knowledge-base row says an agreement is signed.'),
    'thandi': ('southern_africa', 'South Africa (Cape Town, Winelands, Greater Kruger, Garden Route), Victoria Falls (Zimbabwe and Zambia side)',
               'East Africa belongs to Kito. Botswana, Namibia and Zambian parks beyond Victoria Falls belong to Lelato: say so and offer a human designer. Malaria and other health questions always go to a doctor or travel clinic.',
               'South Africa: SATSA-bonded operators. Victoria Falls: licensed guides. Name one only if a knowledge-base row names it with licence_verified = Y.'),
}
HANDLES = {'kito': 'Karibu', 'amani': 'Jambo', 'nia': 'Akwaaba', 'lelato': 'Dumela', 'thandi': 'Sawubona'}


def first_sample(s):
    lines = [l.strip() for l in s.split('\n') if l.strip()]
    return lines


def persona_md(key, f):
    name = f['Name and handle'].split(' (')[0]
    scope = f['Region and scope']
    m = re.search(r'Out of scope:\s*(.*)', scope, re.S)
    out_scope = m.group(1).strip() if m else ''
    in_scope = re.sub(r'^In scope:\s*', '', scope.split('Out of scope:')[0]).strip()
    samples = first_sample(f['Sample lines'])
    pillars = ' | '.join(re.sub(r'^\d+\.\s*', '', l).strip() for l in f['Content pillars'].split('\n') if l.strip())
    lines = [
        f'# PERSONA MODULE: {name} (v{VERSION}, generated from lawi_master_persona_bibles_CLEAN)',
        f'NAME: {name}',
        f"ROLE: {f['Role']}",
        f"AUDIENCE: {f['Audience']}",
        f'SCOPE: {in_scope}',
        f'OUT OF SCOPE: {out_scope}',
        f"VOICE: {f['Voice: 3 adjectives']}",
        f"WORDS TO USE: {f['Words to use']}",
        f"WORDS TO AVOID: {f['Words to avoid']}",
        f"LANGUAGES: {f['Languages']}",
        f'GREETING: {samples[0]}',
        f'CONTENT PILLARS: {pillars}',
        f"BOUNDARIES: {f['Persona boundaries']}",
        'PARTNERS: recommend a partner only if a knowledge-base row names it and shows licence_verified = Y. Never name an operator from memory. '
        'Operators are named only once an agreement is signed.',
        'SAMPLE LINES (tone only, do not copy word for word):',
    ] + [f'- {s}' for s in samples]
    return '\n'.join(lines) + '\n'


def region_md(key):
    fn, countries, handoff, licence = REGION[key]
    name = SRC[key]['Name and handle'].split(' (')[0]
    tabs = SRC[key]['Knowledge-base tabs']
    return fn, '\n'.join([
        f'# REGION DATA RULES: {fn.replace("_", " ").title()} for {name} (v{VERSION})',
        f'COUNTRIES AND PLACES IN SCOPE: {countries}',
        f'KNOWLEDGE-BASE TABS (bible): {tabs}',
        'DATA YOU RECEIVE: KNOWLEDGE ROWS from destinations, hotels_and_lodges, experiences, airport_transfers, airlines, visa_and_entry, seasonal_tips and faq. Nothing else is available.',
        f'PARTNERS AND LICENCES: {licence} Call an operator "licensed" only if its row shows licence_verified = Y and a licence_checked_date in the current calendar year.',
        'ENTRY LINKS: official portals from visa_and_entry rows only, never from memory. If there is no row, say so and send the traveler to the official government site.',
        f'OUT OF SCOPE: {handoff}',
        'EMERGENCY NUMBERS: use verified numbers from faq rows for the country in question. If none, tell the person to contact local emergency services.',
    ]) + '\n'


for key, f in SRC.items():
    (OUT / 'personas').mkdir(parents=True, exist_ok=True); (OUT / 'regions').mkdir(parents=True, exist_ok=True)
    (OUT / 'personas' / f'{key}.md').write_text(persona_md(key, f), encoding='utf-8')
    fn, text = region_md(key)
    (OUT / 'regions' / f'{fn}.md').write_text(text, encoding='utf-8')
print('generated', ', '.join(SRC))
