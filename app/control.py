class Cancelled(RuntimeError):
    """A durable stop request, never an automatic retry."""


STOPPED = ('cancelling', 'cancelled', 'paused', 'deleted')
UNAVAILABLE = ('delete_requested', 'deleting', 'delete_failed', 'deleted')


def check_job(connection, job_id):
    row = connection.execute('SELECT status FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row or row[0] in STOPPED:
        raise Cancelled('작업 중단 요청을 반영했습니다. 저장된 결과는 유지됩니다.')
    if connection.execute("SELECT 1 FROM job_files j JOIN files f ON f.id=j.file_id WHERE j.job_id=? AND f.status IN ('delete_requested','deleting','delete_failed','deleted')", (job_id,)).fetchone():
        raise Cancelled('작업에 사용한 파일의 삭제가 요청되었습니다.')
