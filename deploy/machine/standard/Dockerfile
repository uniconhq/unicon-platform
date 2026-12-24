# Standard: a grading machine that is one container, holding exec, the runner
# and start.py. scripts/build-images.py builds it with machine/ as its context.
ARG EXEC_IMAGE
ARG RUNNER_IMAGE

FROM ${RUNNER_IMAGE} AS runner

FROM ${EXEC_IMAGE}
ARG EXEC_IMAGE
ENV UNICON_EXEC_DIGEST=${EXEC_IMAGE#*@}
COPY --from=runner /bin/forgejo-runner /usr/local/bin/forgejo-runner
COPY setup.py standard/start.py /usr/local/lib/unicon-machine/
# Everything in the container, the runner too, runs where exec can make boxes,
# and nothing as the computer's root.
ENTRYPOINT ["box-namespace", "python3", "/usr/local/lib/unicon-machine/start.py"]
