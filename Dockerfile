FROM python:3.12-slim
WORKDIR /reader
COPY scripts/newsarchive.py scripts/library.py scripts/editions.py scripts/listen.py scripts/library.html scripts/episode.py scripts/narrate.py scripts/capture.py ./
USER 65532:65532
ENTRYPOINT ["python", "-B", "library.py", "--container", "--library", "/library", "--state", "/state", "--password-file", "/run/reader-password", "--audio", "/audio"]
