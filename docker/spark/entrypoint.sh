#!/usr/bin/env bash
# Entrypoint for the chowdeck/spark image. The first argument picks the role:
#
#   master    standalone master            UI :8090
#   worker    standalone worker            UI :8091
#   history   Spark History Server         UI :18080 (finished + running apps)
#   connect   Spark Connect server         gRPC :15002, its driver UI :4040
#   jupyter   JupyterLab                   :8888 (sessions go through Spark Connect)
#   submit    spark-submit "$@"            one-off jobs (what Airflow will run)
#   shell     bash
#   anything else is executed as given.
set -euo pipefail

CONF_DIR=/opt/spark/conf
cp "$CONF_DIR/spark-defaults.template.conf" "$CONF_DIR/spark-defaults.conf"
{
    echo
    echo "# --- added by the entrypoint from the environment ---"
    # Executors connect back to the driver: advertise the container IP, which
    # works for named services and for one-off `docker compose run` containers.
    echo "spark.driver.host $(hostname -i | awk '{print $1}')"
    if [[ -n "${POLARIS_CREDENTIAL:-}" ]]; then
        echo "spark.sql.catalog.lakehouse.credential ${POLARIS_CREDENTIAL}"
    fi
} >> "$CONF_DIR/spark-defaults.conf"

role="${1:-shell}"
[[ $# -gt 0 ]] && shift

case "$role" in
    master)
        exec spark-class org.apache.spark.deploy.master.Master \
            --host "$(hostname)" --port 7077 --webui-port "${SPARK_MASTER_WEBUI_PORT:-8090}" "$@"
        ;;
    worker)
        exec spark-class org.apache.spark.deploy.worker.Worker \
            --webui-port "${SPARK_WORKER_WEBUI_PORT:-8091}" \
            --cores "${SPARK_WORKER_CORES:-4}" --memory "${SPARK_WORKER_MEMORY:-3g}" \
            --work-dir /opt/spark/work \
            "${SPARK_MASTER_URL:-spark://spark-master:7077}" "$@"
        ;;
    history)
        exec spark-class org.apache.spark.deploy.history.HistoryServer "$@"
        ;;
    connect)
        exec spark-submit \
            --class org.apache.spark.sql.connect.service.SparkConnectServer \
            --name "chowdeck-spark-connect" \
            --conf spark.connect.grpc.binding.port=15002 \
            "$@" spark-internal
        ;;
    jupyter)
        exec jupyter lab \
            --ip 0.0.0.0 --port 8888 --no-browser \
            --ServerApp.root_dir=/home/spark/notebooks \
            --IdentityProvider.token="${JUPYTER_TOKEN:?JUPYTER_TOKEN must be set}" "$@"
        ;;
    submit)
        exec spark-submit "$@"
        ;;
    shell)
        exec bash "$@"
        ;;
    *)
        exec "$role" "$@"
        ;;
esac
