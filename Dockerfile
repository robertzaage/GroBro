# Home Assistant builds the add-on from this Dockerfile, the container image uses it as well
FROM python:3.13-alpine

# openssl creates the self-signed certificate of the built-in device broker
RUN apk add --no-cache jq openssl

COPY requirements.txt /tmp
ENV PATH="/venv/bin:$PATH"
RUN python3 -m venv /venv && \
    pip install --no-cache-dir -r /tmp/requirements.txt

WORKDIR /app
COPY . /app
RUN chmod +x ./run.sh

HEALTHCHECK --interval=60s --timeout=10s --start-period=120s CMD ["python3", "-m", "grobro.health"]

CMD [ "./run.sh" ]
