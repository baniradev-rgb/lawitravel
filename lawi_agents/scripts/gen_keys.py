"""Print fresh random keys for .env. Store them in a secrets manager, not in git.
LOSING LAWI_CHECKPOINT_AES_KEY OR LAWI_VAULT_KEY MAKES THE ENCRYPTED DATA UNREADABLE: back them up."""
import base64, os
for name in ('LAWI_CHECKPOINT_AES_KEY', 'LAWI_VAULT_KEY', 'LAWI_THREAD_PEPPER'):
    print(f'{name}={base64.b64encode(os.urandom(32)).decode()}')
