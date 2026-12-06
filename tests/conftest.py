import os
import tempfile

# main.app is created on import. Keep collection and subprocesses off the live data.
_session_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ['NOTES_DATA_DIR'] = _session_data.name
