# File sources (development)

Drop folder of file-backed data views (`kind: file`, for example a DATEV CSV export). The
gateway mounts this directory read-only at `/var/lib/papaia-studio/file-sources`
(`PAPAIA_STUDIO_FILE_SOURCES_DIR`) of the add-on gateway; data-source paths are relative to it, and `..` or absolute
paths are refused. Point `PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR` in `.env` at another folder for
real exports. Keep real data out of the repository.
