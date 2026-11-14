# build context = repo root:
#   docker build -f src/chromadb/Dockerfile --build-arg PROCESSOR_IMAGE=<data-processor image> -t betterpaws-chroma .
#
# ChromaDB 0.6.3 with the knowledge base already loaded into the image.
#
# Cloud Run keeps a container's files only as long as that container lives, and it replaces instances whenever
# it likes (min-instances keeps one running, not the same one). With the vectors loaded into a running
# instance by a job, every replacement started an empty collection. Here the collection is built once, at
# image build time, by the data-processor image (same chunker, same MiniLM model, same chromadb version, same
# knowledge_base/docs it carries), so every instance starts with the full collection and the same collection
# id, and the image tag pins the KB snapshot that is being served.
ARG PROCESSOR_IMAGE=betterpaws-data-processor:local

FROM ${PROCESSOR_IMAGE} AS index
# KB_DIR=/srv/kb/docs in that image; embed_load resets the collection and fails if the count is off
RUN python -m pipeline.chunk \
 && CHROMA_PATH=/chroma-data CHROMA_URL=embedded ANONYMIZED_TELEMETRY=False python -m pipeline.embed_load

FROM chromadb/chroma:0.6.3
COPY --from=index /chroma-data /chroma/chroma
# provenance next to the data: KB snapshot id, chunk counts, embedding model
COPY --from=index /artifacts/kb/manifest.json /artifacts/kb/vectordb.json /chroma/kb/
ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
# without IS_PERSISTENT the server starts an empty in-memory store and ignores /chroma/chroma
ENV IS_PERSISTENT=TRUE PERSIST_DIRECTORY=/chroma/chroma ANONYMIZED_TELEMETRY=FALSE GIT_SHA=$GIT_SHA
