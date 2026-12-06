"""Catalog and opt-in settings for providers available through the server's Pi CLI."""
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

PROVIDERS = {
    'anthropic': ('Anthropic · Claude', 'pi auth login anthropic --api-key'),
    'google': ('Google · Gemini', 'pi auth login google --api-key'),
    'github-copilot': ('GitHub Copilot', 'pi auth login github-copilot'),
    'openrouter': ('OpenRouter', 'pi auth login openrouter --api-key'),
}
MODEL_ID = re.compile(r'[A-Za-z0-9_-][A-Za-z0-9_./-]{0,199}')


def pi_environment():
    env = {key: value for key, value in os.environ.items() if not any(
        term in key.upper() for term in ('TOKEN', 'API_KEY', 'SECRET', 'BASE_URL', 'PI_CODING_AGENT_DIR')
    )}
    return {**env, 'PI_SKIP_VERSION_CHECK': '1'}


def pi_probe(*arguments):
    from .desk_pi import runtime_paths
    node,cli=runtime_paths()
    return subprocess.run(
        [str(node), str(cli), *arguments], env=pi_environment(), stdin=subprocess.DEVNULL,
        capture_output=True, timeout=15, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


def credential_status(provider):
    try:
        response = pi_probe('auth', 'check', '--provider', provider, '--json', '--no-refresh')
        result = json.loads(response.stdout)
        if response.returncode == 0 and result.get('provider') == provider and result.get('status') == 'ready':
            if provider != 'openai-codex' or result.get('authType') == 'oauth':
                return 'ready'
        return 'login'
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return 'unavailable'


def provider_statuses(providers):
    providers = tuple(providers)
    if not providers:
        return {}
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        return dict(zip(providers, pool.map(credential_status, providers)))


def pi_catalog(providers):
    if not providers:
        return []
    try:
        response = pi_probe('--no-extensions', '--no-skills', '--no-mcp', '--list-models')
        if response.returncode:
            raise ValueError()
        rows = response.stdout.decode('utf-8', errors='replace').splitlines()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise ValueError('Pi 모델 목록을 불러오지 못했습니다.') from None
    models = {}
    for row in rows:
        columns = row.split()
        if len(columns) != 6:
            continue
        provider, model, _, _, _, images = columns
        if provider not in providers or not MODEL_ID.fullmatch(model):
            continue
        key = f'pi:{provider}:{model}'
        models[key] = {
            'id': key, 'model': model, 'displayName': model, 'provider': provider,
            'providerName': PROVIDERS[provider][0], 'images': images == 'yes',
            'supportedReasoningEfforts': [],
        }
    return list(models.values())


def enabled_providers(store):
    return {row['provider'] for row in store.all('SELECT provider FROM desk_providers')}


def picker_models(chat):
    selected = enabled_providers(chat.store) & PROVIDERS.keys()
    ready = {provider for provider, status in provider_statuses(selected).items() if status == 'ready'}
    try:
        extra = pi_catalog(ready)
    except ValueError:
        extra = []
    try:
        builtin = chat.catalog()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        if not extra:
            raise
        builtin = []
    return [dict(model, provider='openai-codex', providerName='ChatGPT') for model in builtin] + extra


def resolve_model(chat, selection):
    if not isinstance(selection, str):
        raise ValueError('선택 가능한 모델을 확인하세요.')
    if not selection.startswith('pi:'):
        models = chat.catalog()
    else:
        parts = selection.split(':')
        provider = parts[1]
        if len(parts) != 3 or provider not in PROVIDERS or not MODEL_ID.fullmatch(parts[2]):
            raise ValueError('프로바이더와 모델을 확인하세요.')
        if provider not in enabled_providers(chat.store):
            raise ValueError('프로바이더 관리에서 이 프로바이더를 추가하세요.')
        if credential_status(provider) != 'ready':
            raise ValueError('서버 PC의 Pi에서 이 프로바이더에 로그인하세요.')
        models = pi_catalog({provider})
    model = next((item for item in models if item['id'] == selection), None) if selection else next(
        (item for item in models if item.get('isDefault')), None
    )
    if not model:
        raise ValueError('선택 가능한 모델을 확인하세요.')
    return model


def install(app, chat):
    store = chat.store
    store.execute('CREATE TABLE IF NOT EXISTS desk_providers (provider TEXT PRIMARY KEY)')

    @app.get('/api/study-workspace/providers')
    def providers():
        from .desk_pi import runtime_paths
        node,cli=runtime_paths()
        selected = enabled_providers(store)
        states = provider_statuses(PROVIDERS)
        try:
            models = pi_catalog({provider for provider, status in states.items() if status == 'ready'})
        except ValueError:
            models = []
        return [{'id': provider, 'name': title, 'command': command,
                 'powershell': f"& '{node}' '{cli}' {command.removeprefix('pi ')}",
                 'enabled': provider in selected,
                 'status': states[provider], 'models': sum(model['provider'] == provider for model in models)}
                for provider, (title, command) in PROVIDERS.items()]

    @app.post('/api/study-workspace/providers')
    def update(body: dict):
        provider, enable = body.get('id'), body.get('enabled')
        if not isinstance(provider, str) or provider not in PROVIDERS or type(enable) is not bool:
            raise ValueError('지원하는 프로바이더를 선택하세요.')
        if enable:
            store.execute('INSERT OR IGNORE INTO desk_providers VALUES(?)', (provider,))
        else:
            store.execute('DELETE FROM desk_providers WHERE provider=?', (provider,))
        return {'ok': True}

    @app.get('/api/study-workspace/models')
    def models():
        return {'models': picker_models(chat)}
