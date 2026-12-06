"""Course catalog, direct reads and stable workbook citation labels."""
from . import chat_files


def catalog(store, course_ids):
    if not course_ids:
        return {}
    if client := getattr(store,'classroom_client',None):
        return client.call('catalog',ids=course_ids)
    marks = ','.join('?' for _ in course_ids)
    rows = store.all(
        f"""SELECT f.id, f.name, f.kind, c.name AS course,
              (SELECT max(number)+1 FROM pages WHERE file_id=f.id) AS pages,
              (SELECT max(ordinal)+1 FROM segments WHERE file_id=f.id) AS segments
            FROM files f JOIN courses c ON c.id=f.course_id
            WHERE c.deleted=0 AND f.course_id IN ({marks}) AND f.status='ready'
              AND f.kind IN ('material','script')
            ORDER BY c.position, f.kind, f.name, f.id""",
        tuple(course_ids),
    )
    result = {}
    for row in rows:
        count = row['pages'] if row['kind'] == 'material' else row['segments']
        if count:
            result[row['id']] = {
                'name': row['name'], 'kind': row['kind'], 'course': row['course'],
                'total': count, 'unit': '쪽' if row['kind'] == 'material' else '구간',
            }
    return result


def read(store, course_ids, file_id, start, end):
    if client := getattr(store,'classroom_client',None):
        import base64
        data, imgs = client.call('read',ids=course_ids,file=file_id,start=start,end=end)
        return data,[base64.b64decode(x) for x in imgs]
    if (
        not isinstance(file_id, str) or not 1 <= len(file_id) <= 100
        or type(start) is not int or type(end) is not int
        or start < 1 or not 1 <= end - start + 1 <= 4
    ):
        raise ValueError('파일 ID와 읽을 쪽 또는 구간을 최대 4개까지 지정하세요.')
    with store.asset_lock:
        row = store.one(
            'SELECT f.course_id, f.name, f.kind FROM files f JOIN courses c '
            'ON c.id=f.course_id WHERE f.id=? AND f.status=? AND c.deleted=0',
            (file_id, 'ready'),
        )
        if not row or row['course_id'] not in course_ids or row['kind'] not in ('material', 'script'):
            raise ValueError('이 대화에서 읽을 수 있는 강의자료를 선택하세요.')
        if row['kind'] == 'script':
            segments = store.all(
                'SELECT ordinal+1 AS number, text FROM segments WHERE file_id=? '
                'AND ordinal BETWEEN ? AND ? ORDER BY ordinal',
                (file_id, start - 1, end - 1),
            )
            if len(segments) != end - start + 1:
                raise ValueError('스크립트 목록에서 읽을 구간을 확인하세요.')
            return {'file_id': file_id, 'name': row['name'], 'unit': '구간',
                    'parts': [{'number': x['number'], 'text': x['text'][:4000]} for x in segments]}, []
    return chat_files.read(store, row['course_id'], {
        'type': 'read_file', 'source': 'course', 'file_id': file_id, 'start': start,
        'end': end, 'query': '',
    })


def label(entry, start, end):
    name = entry['name']
    if name.lower().endswith(('.pdf', '.txt', '.pptx', '.ppt')):
        name = name.rsplit('.', 1)[0]
    numbers = str(start) if start == end else f'{start}–{end}'
    return f"{name} {numbers}{entry['unit'] if entry['unit'] == '쪽' else '구간'}"

