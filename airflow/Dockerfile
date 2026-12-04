
FROM apache/airflow:slim-3.4.0-python3.13

USER root

RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

USER airflow

ARG AIRFLOW_VERSION=3.4.0

RUN pip install --no-cache-dir \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-3.13.txt" \
    "apache-airflow==${AIRFLOW_VERSION}" \
    "psycopg2-binary" \
    "psycopg[binary]" \
    "pandas" \
    "pydantic[email]>=2,<3"

COPY --chown=airflow:root src /opt/airflow/src

ENV PYTHONPATH=/opt/airflow
