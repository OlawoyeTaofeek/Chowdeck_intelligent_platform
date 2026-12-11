# Spark for the lakehouse: one image for every Spark role in docker-compose
# (master, worker, history server, Spark Connect server, JupyterLab).
#
# Spark 4.1 because that is the newest Spark that Iceberg 1.12 supports
# (there is no iceberg-spark-runtime-4.2/4.3 yet). Bump both together.
#
# Added on top of the official image:
#   - Iceberg Spark runtime + AWS bundle  (Iceberg tables via the Polaris REST catalog)
#   - hadoop-aws + S3 transfer manager    (s3a:// reads of raw files in MinIO, e.g. dlt output)
#     + the AWS SDK's apache-client: hadoop-aws builds its S3 client on the SDK's Apache (v4)
#     HTTP client, and iceberg-aws-bundle 1.12 only ships the newer apache5 one. The rest of
#     the AWS SDK comes from iceberg-aws-bundle, so the 600 MB SDK bundle is not needed.
#   - OpenLineage Spark listener          (lineage events to Marquez)
#   - PostgreSQL JDBC driver              (reading the source database)
#   - JupyterLab + Spark Connect client libraries

ARG SPARK_VERSION=4.1.4
FROM apache/spark:${SPARK_VERSION}-scala2.13-java17-python3-ubuntu

ARG ICEBERG_VERSION=1.12.0
# Must match the AWS SDK version inside iceberg-aws-bundle-${ICEBERG_VERSION}.
ARG AWS_SDK_VERSION=2.54.17
# Must match the hadoop-client jars shipped with Spark (hadoop-client-api-3.4.2.jar).
ARG HADOOP_VERSION=3.4.2
ARG OPENLINEAGE_VERSION=1.55.0
ARG POSTGRES_JDBC_VERSION=42.7.15

USER root

# Optional extra root CAs (antivirus / proxy HTTPS interception): docker/certs/*.crt
COPY certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

ARG MAVEN=https://repo1.maven.org/maven2
RUN cd /opt/spark/jars \
    && curl -fsSLO "${MAVEN}/org/apache/iceberg/iceberg-spark-runtime-4.1_2.13/${ICEBERG_VERSION}/iceberg-spark-runtime-4.1_2.13-${ICEBERG_VERSION}.jar" \
    && curl -fsSLO "${MAVEN}/org/apache/iceberg/iceberg-aws-bundle/${ICEBERG_VERSION}/iceberg-aws-bundle-${ICEBERG_VERSION}.jar" \
    && curl -fsSLO "${MAVEN}/org/apache/hadoop/hadoop-aws/${HADOOP_VERSION}/hadoop-aws-${HADOOP_VERSION}.jar" \
    && curl -fsSLO "${MAVEN}/software/amazon/awssdk/s3-transfer-manager/${AWS_SDK_VERSION}/s3-transfer-manager-${AWS_SDK_VERSION}.jar" \
    && curl -fsSLO "${MAVEN}/software/amazon/awssdk/apache-client/${AWS_SDK_VERSION}/apache-client-${AWS_SDK_VERSION}.jar" \
    && curl -fsSLO "${MAVEN}/io/openlineage/openlineage-spark_2.13/${OPENLINEAGE_VERSION}/openlineage-spark_2.13-${OPENLINEAGE_VERSION}.jar" \
    && curl -fsSLO "${MAVEN}/org/postgresql/postgresql/${POSTGRES_JDBC_VERSION}/postgresql-${POSTGRES_JDBC_VERSION}.jar" \
    && chown spark:spark /opt/spark/jars/*.jar

# Python side: JupyterLab and the Spark Connect client dependencies.
# PySpark itself is the copy inside $SPARK_HOME/python (exactly this Spark version).
RUN pip3 install \
        "jupyterlab>=4.4,<5" \
        "pandas>=2.2,<3" "pyarrow>=19" \
        "grpcio>=1.67" "grpcio-status>=1.67" "googleapis-common-protos>=1.65" \
        "zstandard>=0.23" "pyyaml>=6" "matplotlib>=3.9"

ENV PYTHONPATH=/opt/spark/python:/opt/spark/python/lib/py4j-src.zip \
    PATH=/opt/spark/bin:/opt/spark/sbin:${PATH} \
    HOME=/home/spark \
    PYSPARK_PYTHON=python3

# py4j's zip name carries its version; expose it under a stable name for PYTHONPATH.
RUN ln -s /opt/spark/python/lib/py4j-*-src.zip /opt/spark/python/lib/py4j-src.zip \
    && mkdir -p /home/spark/notebooks /opt/spark/conf /opt/spark/events /opt/spark/work \
    && chown -R spark:spark /home/spark /opt/spark/conf /opt/spark/events /opt/spark/work

COPY --chown=spark:spark spark/spark-defaults.conf /opt/spark/conf/spark-defaults.template.conf
COPY --chown=spark:spark spark/log4j2.properties /opt/spark/conf/log4j2.properties
COPY --chown=spark:spark --chmod=755 spark/entrypoint.sh /usr/local/bin/chowdeck-spark

USER spark
WORKDIR /home/spark

ENTRYPOINT ["/usr/local/bin/chowdeck-spark"]
CMD ["shell"]
