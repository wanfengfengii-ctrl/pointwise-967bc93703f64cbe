from archive.sealing import load_sealed_by_number, seal_archive


def archive(db, session_id=None, archive_number=None, hooks=None):
    if (session_id is None) == (archive_number is None):
        return {'status': 'rejected', 'reason': 'invalid_fields'}
    if archive_number is None:
        return seal_archive(db, session_id, hooks)
    document = load_sealed_by_number(db, archive_number)
    if document is None:
        return {'status': 'rejected', 'reason': 'unknown_archive'}
    return {'status': 'archived', 'archive': document}
