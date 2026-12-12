# FreeHand harness for the SOL Space Race simulation. Build context: this directory only (no secrets).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Reviewed upstream commit of https://github.com/microsoft/FreeHand
ARG FREEHAND_COMMIT=67a968330f376e5b3791e2778caf27cd908c5781
ARG AZURE_CLI_VERSION=2.94.1

RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl ca-certificates jq \
 && rm -rf /var/lib/apt/lists/*

# FreeHand's dependencies come from its own uv.lock at FREEHAND_COMMIT, with hashes.
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock \
 && pip install --no-cache-dir --no-deps "git+https://github.com/microsoft/FreeHand@${FREEHAND_COMMIT}" \
 && python -m venv /opt/az \
 && /opt/az/bin/pip install --no-cache-dir "azure-cli==${AZURE_CLI_VERSION}" \
 && ln -s /opt/az/bin/az /usr/local/bin/az \
 && rm /tmp/requirements.lock

RUN useradd --uid 10001 --create-home --shell /bin/bash freehand \
 && install -d -o 10001 -g 10001 /home/freehand/work
COPY run.sh mission_state.py mission.md strategy.txt config.json /opt/sol/
RUN chmod 0755 /opt/sol/run.sh /opt/sol/mission_state.py \
 && chmod 0644 /opt/sol/mission.md /opt/sol/strategy.txt /opt/sol/config.json \
 && ln -s /opt/sol/mission_state.py /usr/local/bin/mission

# The team's own tools, read-only, from the repository root (BuildKit context `repo`): the recorder, the logistics
# optimizer, the local ascent simulator and VM linter, and the flight software. Their two dependencies are pinned.
COPY team-requirements.lock /tmp/team-requirements.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/team-requirements.lock && rm /tmp/team-requirements.lock
COPY --from=repo ground.py /opt/sol/team/ground.py
COPY --from=repo logistics /opt/sol/team/logistics
COPY --from=repo sim /opt/sol/team/sim
COPY --from=repo tools /opt/sol/team/tools
COPY --from=repo flight_sw /opt/sol/team/flight_sw

USER 10001:10001
ENV HOME=/home/freehand \
    FREEHAND_HOME=/home/freehand/.freehand \
    AZURE_CONFIG_DIR=/home/freehand/.azure
WORKDIR /home/freehand/work
ENTRYPOINT ["/opt/sol/run.sh"]
CMD ["mission"]
