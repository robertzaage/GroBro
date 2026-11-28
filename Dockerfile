# Home Assistant builds the add-on from this Dockerfile, the container image uses it as well
FROM python:3.15-alpine

RUN apk add --no-cache jq

COPY requirements.txt /tmp
ENV PATH="/venv/bin:$PATH"
RUN python3 -m venv /venv && \
    pip install --no-cache-dir -r /tmp/requirements.txt

WORKDIR /app
COPY . /app
RUN chmod +x ./run.sh

CMD [ "./run.sh" ]
