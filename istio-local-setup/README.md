# Istio Local Setup Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-local-setup/)._

This example creates a local [Kubernetes](https://kubernetes.io/) cluster with [Istio](https://istio.io/) on it, so you can try things out without a cloud account. The same cluster works for both sidecar and ambient examples, the [two modes](https://istio.io/latest/docs/overview/dataplane-modes/) of Istio.

## What You Will Build

A cluster of three nodes, with Istio running on it. Most examples in this repository use this setup, and deploy their own applications on it. An example that needs a different configuration says so, and shows how to set it up.

## What You Need

* About 10 minutes to read
* A favourite text editor or IDE
* Windows, macOS or Linux, with at least 8 GB of memory

The next sections install the rest.

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md).

## The Cluster We Build

A Kubernetes cluster is a group of nodes. Usually a node is a server, but here each one is a Docker container. We create three, of two kinds:

* **One control plane node** runs Kubernetes itself. It keeps track of what should run in the cluster, and picks a node for each pod.
* **Two worker nodes** run the pods of your applications.

Istio isn't installed on one of these nodes, but on the cluster: its parts are pods too, spread over the nodes. This is what runs where after this tutorial:

```mermaid
flowchart TB
    subgraph cluster["Kubernetes cluster: istio-local"]
        direction TB
        subgraph cp["node: istio-local-control-plane"]
            direction LR
            k["Kubernetes<br/>control plane"] ~~~ z0["ztunnel"] ~~~ n0["istio-cni-node"]
        end
        subgraph w1["node: istio-local-worker"]
            direction LR
            z1["ztunnel"] ~~~ n1["istio-cni-node"]
        end
        subgraph w2["node: istio-local-worker2"]
            direction LR
            i["istiod"] ~~~ z2["ztunnel"] ~~~ n2["istio-cni-node"]
        end
        cp ~~~ w1 ~~~ w2
    end
```

Istio has three parts:

* **`istiod`** is the control plane of Istio, which is something else than the control plane of Kubernetes: it configures the proxies. There is only one, and it runs on a worker, because Kubernetes keeps normal pods off its control plane node. Which of the two workers can differ in your cluster.
* **`ztunnel`** is the proxy of ambient mode. It runs once on every node, but [listens inside the network of each pod](https://istio.io/latest/docs/ambient/architecture/traffic-redirection/) that is in ambient mode there.
* **`istio-cni-node`** sets up the network rules in a pod that redirect its traffic to the proxy: the sidecar, or ztunnel. The traffic itself doesn't go through it. It also runs on every node.

## General Project Overview

Tools used:

* Docker Desktop 4.103
* kind 0.33
* Kubernetes 1.36
* Gateway API 1.7
* Istio 1.32

```text
istio-local-setup
├── kind-cluster.yaml
└── README.md
```

## Install the Tools

On Windows, start with WSL, and run the commands of this example in PowerShell. On macOS and Linux, start with [Docker Desktop](#docker-desktop).

For every tool, first check if you already have it, and which version. If the command isn't found, the tool isn't installed. After installing one, open a new terminal: one that was already open doesn't find the new command.

### WSL (Windows only)

[WSL](https://learn.microsoft.com/en-us/windows/wsl/about) is the Linux system inside Windows. Docker Desktop runs its containers in it, and ambient mode needs its kernel to be **version 6.6 or later**. Check which one you have:

```bash
wsl --version
```

Look at the line `Kernel version`:

* **No version at all:** install WSL. Open PowerShell as administrator, and run:

  ```bash
  wsl --install --no-distribution
  ```

  Restart Windows if it asks, and check the version again.

* **Older than 6.6:** update WSL, and check the version again:

  ```bash
  wsl --update
  ```

* **6.6 or later:** nothing to do, go on with Docker Desktop.

> [!WARNING]
> Don't skip this check. With an older kernel, Istio installs without an error and sidecar mode works, but the pods in ambient mode never start: they stay in `ContainerCreating`. Those kernels miss a part called `CONNMARK`, which Istio [needs for ambient mode](https://istio.io/latest/docs/ops/deployment/platform-requirements/#kernel-module-requirements-on-cluster-nodes). Microsoft [turned it on](https://github.com/microsoft/WSL2-Linux-Kernel/blob/linux-msft-wsl-6.6.y/arch/x86/configs/config-wsl) in version 6.6 of the WSL kernel.

### Docker Desktop

Docker Desktop runs the containers, and with kind, every node of the cluster is a container.

> [!NOTE]
> Docker Desktop is free for personal use, education and small companies. To use it for work in a company with 250 or more employees, or $10 million or more in yearly revenue, or for a government, you need a [paid subscription](https://docs.docker.com/subscription-billing/desktop-license/).

Check the version:

```bash
docker desktop version
```

We use 4.103.0. To install it on Windows:

1. Download the [Docker Desktop installer](https://docs.docker.com/desktop/setup/install/windows-install/) and run it.
2. On the Configuration screen, choose:

    | Setting | Choose | Why |
    |---|---|---|
    | Installation | **Per-user installation** | needs no administrator rights |
    | Below it | **WSL 2**, not Docker VMM | we tested this example with WSL 2 only |
    | Add shortcut to desktop | as you like | |
    | Share anonymous installer usage data | as you like | the example doesn't need it |

3. Click OK. When it's done, start Docker Desktop and accept the terms.

> [!NOTE]
> We don't use winget for Docker Desktop, because it doesn't show this screen and installs for all users.

On macOS and Linux, follow the [Docker docs](https://docs.docker.com/get-started/get-docker/).

With Docker Desktop running, check the kernel that your containers get, also on macOS and Linux:

```bash
docker info --format '{{.KernelVersion}}'
```

The version it prints should be **6.6 or later**, for ambient mode. If it's older:

* **On Windows,** update WSL as described above, and restart Windows.
* **On macOS and Linux,** update Docker Desktop, which brings its own kernel.

> [!NOTE]
> Docker Desktop can also run a Kubernetes cluster itself, in its settings. We don't use it, so leave it off. With kind, the cluster is the same for everyone, and you can throw it away with one command.

### kind

[kind](https://kind.sigs.k8s.io/) stands for "Kubernetes in Docker": it creates the cluster. So Docker Desktop has to be running first. Check that:

```bash
docker version
```

It shows a `Client` and a `Server` part. If you get an error instead of the `Server` part, start Docker Desktop and try again.

Then check the version of kind:

```bash
kind version
```

We use 0.33.0. If kind isn't found, or is older, install it. On Windows we do that with [winget](https://learn.microsoft.com/en-us/windows/package-manager/winget/), which comes with Windows 11:

```bash
winget install Kubernetes.kind --version 0.33.0
```

On macOS and Linux, follow the [kind docs](https://kind.sigs.k8s.io/docs/user/quick-start/#installation).

### kubectl

[kubectl](https://kubernetes.io/docs/reference/kubectl/) sends our commands to the cluster. It comes with Docker Desktop, so there is nothing to install. Check the version:

```bash
kubectl version --client
```

Docker Desktop 4.103 brings version 1.36. Without Docker Desktop, follow the [Kubernetes docs](https://kubernetes.io/docs/tasks/tools/).

### istioctl

[istioctl](https://istio.io/latest/docs/ops/diagnostic-tools/istioctl/) installs Istio on the cluster. Check the version:

```bash
istioctl version --remote=false
```

We use 1.32.2. The version of istioctl is also the version of Istio you get on the cluster, so take the same one. On Windows:

```bash
winget install Istio.Istio --version 1.32.2
```

On macOS and Linux:

```bash
curl -L https://istio.io/downloadIstio | ISTIO_VERSION=1.32.2 sh -
```

This downloads Istio to the folder `istio-1.32.2`. `istioctl` is in its `bin` folder, so add that one to your `PATH`, as the [Istio docs](https://istio.io/latest/docs/setup/additional-setup/download-istio-release/) show.

## Get the Files

The commands from here on use the files of this repository, so clone it with [Git](https://git-scm.com/):

```bash
git clone https://github.com/code-not-found/service-mesh-istio.git
```

Without Git, [download the ZIP file](https://github.com/code-not-found/service-mesh-istio/archive/refs/heads/main.zip) and extract it. Its folder is called `service-mesh-istio-main`.

Then go to the folder of this example, and run the next commands there:

```bash
cd service-mesh-istio/istio-local-setup
```

## Create the Cluster

By default, kind creates a cluster with one node. We want three, so we describe them in a [configuration file](https://kind.sigs.k8s.io/docs/user/configuration/), `kind-cluster.yaml`:

```yaml
apiVersion: kind.x-k8s.io/v1alpha4
kind: Cluster
name: istio-local
nodes:
- role: control-plane
- role: worker
- role: worker
```

With two workers, a call can go from one node to another, as in a real cluster. Create it:

```bash
kind create cluster --config kind-cluster.yaml --image kindest/node:v1.36.4
```

The `--image` option picks the Kubernetes version. We use 1.36 because `kubectl` has that version too, and the two should be [at most one version apart](https://kubernetes.io/releases/version-skew-policy/#kubectl). Istio 1.32 [supports](https://istio.io/latest/docs/releases/supported-releases/) it as well. The exact image, `v1.36.4`, is the one for 1.36 in the [release notes of kind 0.33](https://github.com/kubernetes-sigs/kind/releases/tag/v0.33.0).

kind also points `kubectl` at the new cluster, so you can ask for its nodes:

```bash
kubectl get nodes
```

The output should look like this:

```text
NAME                        STATUS   ROLES           AGE   VERSION
istio-local-control-plane   Ready    control-plane   28s   v1.36.4
istio-local-worker          Ready    <none>          17s   v1.36.4
istio-local-worker2         Ready    <none>          17s   v1.36.4
```

All three nodes should be `Ready`. If one shows `NotReady`, wait a few seconds and try again. `<none>` is normal for the workers: kind gives only the control plane a role.

## Install Istio

Istio uses the [Gateway API](https://gateway-api.sigs.k8s.io/) for [waypoints](https://istio.io/latest/docs/ambient/usage/waypoint/), an optional part of ambient mode. It's an extension of Kubernetes that isn't in the cluster by default, so install it first:

```bash
kubectl apply --server-side -f https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.7.0/standard-install.yaml
```

The Gateway API only adds new types to Kubernetes, and doesn't start any pods. So to check that it's there, ask for its types:

```bash
kubectl api-resources --api-group=gateway.networking.k8s.io
```

The output should look like this:

```text
NAME                 SHORTNAMES   APIVERSION                     NAMESPACED   KIND
backendtlspolicies   btlspolicy   gateway.networking.k8s.io/v1   true         BackendTLSPolicy
gatewayclasses       gc           gateway.networking.k8s.io/v1   false        GatewayClass
gateways             gtw          gateway.networking.k8s.io/v1   true         Gateway
grpcroutes                        gateway.networking.k8s.io/v1   true         GRPCRoute
httproutes                        gateway.networking.k8s.io/v1   true         HTTPRoute
listenersets         lset         gateway.networking.k8s.io/v1   true         ListenerSet
referencegrants      refgrant     gateway.networking.k8s.io/v1   true         ReferenceGrant
tcproutes                         gateway.networking.k8s.io/v1   true         TCPRoute
tlsroutes                         gateway.networking.k8s.io/v1   true         TLSRoute
udproutes                         gateway.networking.k8s.io/v1   true         UDPRoute
```

A waypoint is a `Gateway`, so that is the one we need. If the list is empty, the Gateway API isn't installed.

Then install Istio:

```bash
istioctl install --set profile=ambient --set meshConfig.accessLogFile=/dev/stdout -y
```

* **`profile=ambient`** installs what ambient mode needs, on top of what sidecar mode needs. So this one [profile](https://istio.io/latest/docs/setup/additional-setup/config-profiles/) serves both.
* **`meshConfig.accessLogFile=/dev/stdout`** makes the [Envoy](https://www.envoyproxy.io/) proxies of Istio [log the calls](https://istio.io/latest/docs/tasks/observability/logs/access-log/) they handle, so the examples can look at them.

It takes about a minute, and ends with "enjoy Istio without sidecars!". That is only the message of this profile: sidecar mode works too.

Istio runs in a namespace of its own, `istio-system`. The `-o wide` option also shows the node of each pod:

```bash
kubectl get pod -n istio-system -o wide
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE   IP           NODE                        NOMINATED NODE   READINESS GATES
istio-cni-node-6nmhh      1/1     Running   0          52s   10.244.1.2   istio-local-worker2         <none>           <none>
istio-cni-node-8brwp      1/1     Running   0          52s   10.244.0.5   istio-local-control-plane   <none>           <none>
istio-cni-node-sln6v      1/1     Running   0          52s   10.244.2.2   istio-local-worker          <none>           <none>
istiod-59cf577bbb-zn6g9   1/1     Running   0          52s   10.244.1.3   istio-local-worker2         <none>           <none>
ztunnel-8dl9t             1/1     Running   0          18s   10.244.0.6   istio-local-control-plane   <none>           <none>
ztunnel-dd4ht             1/1     Running   0          18s   10.244.2.3   istio-local-worker          <none>           <none>
ztunnel-h4ndn             1/1     Running   0          18s   10.244.1.4   istio-local-worker2         <none>           <none>
```

* **`istiod`** is the control plane: it configures all the proxies.
* **`ztunnel`** is the shared proxy of ambient mode, with one pod per node.
* **`istio-cni-node`** writes the network rules that send the traffic of a pod to its proxy: the sidecar, or ztunnel in ambient mode. It also has one pod per node.

All of them should be `Running`. There is no sidecar and no waypoint yet: you add those together with your applications.

## Come Back to the Cluster

The cluster stays until you delete it. To use it again later, for example after a restart of your computer, start Docker Desktop first. Then point `kubectl` at the cluster, in case it uses another one by now. kind puts `kind-` in front of the name:

```bash
kubectl config use-context kind-istio-local
```

Check that the pods of Istio are `Running`, and show `1/1`:

```bash
kubectl get pod -n istio-system
```

After a restart, that takes about a minute. Don't look at the nodes for this: they already show `Ready` while the pods are still starting.

If `kubectl` can't connect, the nodes may not be running. They are containers, so start them with Docker, and check again after a minute:

```bash
docker start istio-local-control-plane istio-local-worker istio-local-worker2
```

If that doesn't help, delete the cluster as shown below, and create it again.

## Clean up

Keep the cluster if you go on with one of the other examples. When you don't need it anymore, delete it, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to set up a local cluster of three nodes with kind, and install Istio on it, ready for sidecar and ambient mode. Next, the [sidecar](../istio-sidecar-hello-world/README.md) and [ambient](../istio-ambient-hello-world/README.md) hello world examples deploy two applications on this cluster, and look at a call between them. Start with the sidecar one if you are new to service meshes.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
