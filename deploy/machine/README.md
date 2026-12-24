# Grading machines

A grading machine runs one Forgejo runner, which takes one job at a time.
"Add machine" on the Machines page offers two ways to make one, and both run
every program in exec's sandbox:

- **Standard**: one container on the Docker you have. Nothing else on the
  computer changes.
- **Strict**: a script that takes over an Ubuntu 24.04 machine. Jobs reach
  only Forgejo, behind a wall in the machine's own firewall, and it can grade
  on GPUs.

## Standard

If a program ever broke out of the sandbox, it could read this machine's
token and reach your network. Standard has no firewall against that; Strict
has one.

Paste the line "Add machine" shows. It has this form:

```sh
docker run -it --name unicon-grader --restart unless-stopped -v unicon-cache:/cache --security-opt seccomp=unconfined --security-opt apparmor=rootlesskit --security-opt systempaths=unconfined <image> --server <forgejo> --uuid <uuid> --owner <owner>
```

It checks that the sandbox starts, asks for the machine's token, and ends;
Docker then starts it again in the background, and at every boot. Online on
the Machines page means it takes gradings.

It needs Docker and Linux 5.19 or newer. It was run on Docker Desktop for Mac
(Apple silicon) and on Ubuntu 24.04 (arm64). Debian 12 has no AppArmor
profile named `rootlesskit`: there, write `apparmor=unconfined` instead.

| To | Run |
| --- | --- |
| see what it says | `docker logs unicon-grader` |
| try again after a mistake, or a closed terminal | `docker rm -f unicon-grader`, then the line again |
| update it, once the Machines page says it is out of date | the two lines the page shows, with any option you added to yours; it asks for no token |
| follow the site to a new address | `docker rm -f unicon-grader`, then the first line again with the new address; it asks for no token |
| replace it with another machine | `docker rm -f unicon-grader`, then the new machine's line |
| remove it | delete it on the Machines page, then `docker rm -f unicon-grader && docker volume rm unicon-cache` |

`--memory` and `--cpus`, before the image's name, keep some of the computer
back; the machine offers what they leave, less 1 GB, and needs at least 2 GB.

`--disk 100`, at the end of the line, lets it use 100 GB of disk: 10 GB stay
free, up to 25 hold downloaded packages, and the machine offers the rest.
Set it on Docker Desktop, on Windows or a Mac. Its disk says it is 1 TB however
little the computer has free, and the machine would believe it.

- **The site's address.** The container must reach Forgejo by the name in
  `--server`. A `.localhost` name is the container itself, so a site on the
  same computer needs a `FORGEJO_PUBLIC_URL` both can use, such as
  `http://forgejo.192.168.1.5.nip.io:8080`, with the computer's own address.
- **One machine per computer.** `unicon-cache` holds the machine's identity
  and token, which only root in the container reads, beside the packages it
  downloaded. A second container on that volume says so and does not grade.
- **What it may do to the computer.** Nothing in it runs as the computer's
  root: the image's first script hands over to user 2000000000, whom no
  account of the computer has, and what then runs is root inside the container
  alone. The line's three `--security-opt`s are for that and for the sandbox,
  so do not start another image with them. The container reaches the network
  as any container does; a program it grades reaches none.
- **An update of the site.** Each minute the machine asks Forgejo's address
  for `/-/exec-image`. When the site grades with another exec, it finishes the
  job it has and then takes no more until it is updated.
- **A stop.** `docker stop` or a restart ends the job it is running, which
  fails at once, and Unicon grades the submission again by itself, once.
  After `docker rm -f` or a power cut it is shown as running until Forgejo
  gives it up. The next start clears what the job left.

[standard/](standard/) holds its image and its start script.
`scripts/build-images.py` builds it on the exec image here, and the `standard`
workflow for a release.

## Strict

[setup.py](setup.py) makes an Ubuntu 24.04 machine or VM a grading machine. Unicon serves it
at `/machines/setup.py`, and "Add machine" shows the line to run as root:

```sh
curl -fsSLo setup.py <unicon>/machines/setup.py && sudo python3 setup.py setup --server <forgejo> --uuid <uuid> --owner <owner>
```

It asks for the runner's token, which the same page shows. It needs
Linux 5.19 or newer, docker-ce, docker-ce-rootless-extras, uidmap,
nftables and systemd. A machine with NVIDIA GPUs also needs NVIDIA's
driver and its container toolkit, nvidia-container-toolkit 1.18 or newer.
The script refuses a `.localhost` address, which git takes for the machine itself.

### What it changes

- Two users: `unicon-grader`, whose rootless Docker runs every job, and
  `unicon-runner`, a system user that runs the runner.
- The root Docker daemon is stopped and disabled.
- A network wall (`inet unicon-wall` in nftables): `unicon-grader` reaches
  Forgejo's address and port only. The packets of every other user, and the
  kernel's own, are untouched.
- Forgejo's name is pinned in `/etc/hosts`, and containers get no DNS.
- The cgroup2 hierarchy is remounted with `memory_localevents`, and
  `unicon-grader`'s slice is capped at the machine's memory less 1 GB.
- Every user's own systemd may hand its services limits on CPU, cores,
  disk, memory and processes, which rootless Docker needs
  (`user@.service.d/delegate.conf` in `/etc/systemd/system`).
- On a kernel that restricts user namespaces, an AppArmor profile lets
  rootlesskit make one.
- The runner binary, copied from its image, which is pinned by digest, at
  `/usr/local/bin/forgejo-runner`, its config at
  `/var/lib/unicon-runner/config.yml`.
- Units: `unicon-wall`, `unicon-cgroup`, `unicon-runner` and
  `unicon-prune`, with its timer, in `/etc/systemd/system`, and
  `unicon-docker` as a user unit of `unicon-grader`.
- With NVIDIA's driver loaded: the toolkit's `nvidia-cdi-refresh` service
  writes its CDI spec to `/etc/cdi/nvidia.yaml`
  (`/etc/nvidia-container-toolkit/nvidia-cdi-refresh.env`), which the
  daemon reads, and every job gets every GPU (`--device
  nvidia.com/gpu=all`).

The runner's labels say what the machine has: memory less 1 GB, online
CPUs, disk under Docker's data root, and its GPUs, the smallest one's
memory and the newest CUDA its driver runs, measured in a container
given the GPUs as a job is; a GPU's memory at most 64 MB short of a whole
GB counts as that GB, since a card reports a little under its size (4095
MB for 4 GB). The disk label leaves 10 GB for the system
and a quarter of the filesystem for the package cache, which is capped
there. Each container's log is capped at 20 MB.

Each job names the exec image it runs in, which the machine pulls from
Forgejo, through the wall, with the job's own token, so a new exec release
reaches the machine with its next job. At setup and once a day after,
`unicon-prune` removes every image but the two newest and the
self-test's, `python:3.14-slim`, exec's own base, which setup pulls.

### What it checks

Setup runs the self-test last, and `sudo python3 setup.py self-test`
runs it any time. It checks that the wall is loaded and holds, that the
daemon is rootless on cgroup v2, that memory and process limits bite, that
a box's memory kill does not mark its job killed, that a privileged
container opens no block device, that root Docker is stopped, the kernel's
settings, the slice's cap, and, with NVIDIA's driver loaded, that a job
sees the GPUs. The runner starts only when every check
passes.

### Running it again

Run the same line again, for example after a change to the machine. It stops the runner first, keeps the token, measures
again, and starts the runner once the self-test passes.

### Removing it

Delete the machine on the Machines page first. Then, as root:

```sh
uid=$(id -u unicon-grader)
systemctl disable --now unicon-runner.service unicon-prune.timer unicon-wall.service unicon-cgroup.service
runuser -u unicon-grader -- env XDG_RUNTIME_DIR=/run/user/$uid systemctl --user disable --now unicon-docker.service
loginctl disable-linger unicon-grader
userdel -r unicon-grader && userdel unicon-runner
rm -rf /etc/unicon /var/lib/unicon-runner /usr/local/bin/forgejo-runner \
  /etc/systemd/system/unicon-*.service /etc/systemd/system/unicon-prune.timer \
  /etc/systemd/system/user-$uid.slice.d \
  /etc/systemd/system/user@.service.d/delegate.conf \
  /etc/tmpfiles.d/unicon-docker.conf /etc/apparmor.d/unicon-rootlesskit \
  /etc/nvidia-container-toolkit/nvidia-cdi-refresh.env /etc/cdi/nvidia.yaml
systemctl daemon-reload
```

Then delete the lines from `# unicon machine names: begin` to `end` in
`/etc/hosts`, and turn root Docker back on if you want it. The cgroup
option lasts until the next reboot.
