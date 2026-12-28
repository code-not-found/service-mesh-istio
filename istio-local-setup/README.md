# Istio Local Setup Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-local-setup/)._

This example sets up a local [Kubernetes](https://kubernetes.io/) cluster with [Istio](https://istio.io/), to try things out on your own PC. We install Istio once, and use both of its modes in the same cluster: the sidecar mode and the newer ambient mode.

## What You Will Build

A cluster with two namespaces, `sidecar` and `ambient`. Each one gets the same two applications, `curl` and `httpbin`, but Istio handles their calls in a different way. We make the same call in both, and find it back in the logs of Istio.

## What You Need

* About 6 minutes to read
* A favourite text editor or IDE
* Windows, macOS or Linux. The cluster in this example uses a bit more than 1 GB of memory

The next sections install the rest.

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md).

## Sidecar or Ambient?

Istio puts a proxy between your applications, which encrypts and logs their calls. The two modes differ in **where that proxy runs**:

* **Sidecar mode:** every pod gets a proxy of its own, [Envoy](https://www.envoyproxy.io/), in an extra container.
* **Ambient mode:** the pods stay as they are. All pods on a node share one proxy, [ztunnel](https://istio.io/latest/docs/ambient/architecture/data-plane/).

```mermaid
flowchart LR
    subgraph sidecar["namespace: sidecar"]
        subgraph s1["curl pod"]
            c1["curl"] --> e1["Envoy"]
        end
        subgraph s2["httpbin pod"]
            e2["Envoy"] --> h1["httpbin"]
        end
        e1 -- "encrypted" --> e2
    end
    subgraph ambient["namespace: ambient"]
        subgraph a1["curl pod"]
            c2["curl"]
        end
        subgraph a2["httpbin pod"]
            h2["httpbin"]
        end
    end
    z["ztunnel<br/>(one per node)"]
    c2 --> z
    z --> h2
```

You don't have to choose when you install Istio. You choose per namespace, with a label.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.34
* kind 0.33

```text
istio-local-setup
├── curl.yaml
├── httpbin.yaml
├── namespaces.yaml
└── README.md
```

The two applications are the same as in the [hello world example](../istio-hello-world/README.md), which explains them.

## Install the Tools

| Tool | What it does | Windows | macOS and Linux |
|---|---|---|---|
| Docker Desktop | runs the containers | `winget install Docker.DockerDesktop` | [Docker docs](https://docs.docker.com/get-started/get-docker/) |
| kind | runs a Kubernetes cluster in a Docker container | `winget install Kubernetes.kind` | [kind docs](https://kind.sigs.k8s.io/docs/user/quick-start/#installation) |
| kubectl | talks to the cluster | comes with Docker Desktop | [Kubernetes docs](https://kubernetes.io/docs/tasks/tools/) |
| istioctl | installs Istio | `winget install Istio.Istio --version 1.32.2` | [Istio docs](https://istio.io/latest/docs/setup/additional-setup/download-istio-release/) |

Open a new terminal afterwards, start Docker Desktop, and check that everything is found:

```bash
docker version
kind version
kubectl version --client
istioctl version --remote=false
```

> [!NOTE]
> Docker Desktop can also run a Kubernetes cluster itself, in its settings. We don't use it, so leave it off. With kind, the cluster is the same on every PC, and you can throw it away with one command.

### On Windows: update WSL

Docker Desktop runs its containers in [WSL](https://learn.microsoft.com/en-us/windows/wsl/about), the Linux system inside Windows. It has a version of its own, and updating Docker Desktop doesn't always update it. Ask Docker which Linux kernel it runs on:

```bash
docker info --format '{{.KernelVersion}}'
```

```text
5.15.167.4-microsoft-standard-WSL2
```

**Ambient mode needs 6.6 or later.** Older WSL kernels, such as this 5.15, miss a part called `CONNMARK`, which Istio uses to send the traffic of a pod to ztunnel. If yours is older, quit Docker Desktop and update WSL:

```bash
wsl --update
wsl --shutdown
```

Start Docker Desktop again, and repeat the `docker info` command to see the new version.

> [!WARNING]
> With an old kernel, the installation of Istio still succeeds, and sidecar mode works. Only the pods in ambient mode never start: they stay in `ContainerCreating`.

## Create the Cluster

```bash
kind create cluster --name istio-local --image kindest/node:v1.34.11
```

The `--image` option picks the Kubernetes version. Istio 1.32 [supports](https://istio.io/latest/docs/releases/supported-releases/) Kubernetes 1.33 to 1.37. kind also points `kubectl` at the new cluster:

```bash
kubectl config current-context
```

```text
kind-istio-local
```

## Install Istio

```bash
istioctl install --set profile=ambient --set meshConfig.accessLogFile=/dev/stdout -y
```

* **`profile=ambient`** installs what ambient mode needs, on top of what sidecar mode needs. So this one [profile](https://istio.io/latest/docs/setup/additional-setup/config-profiles/) serves both.
* **`meshConfig.accessLogFile=/dev/stdout`** makes the sidecars [log the calls](https://istio.io/latest/docs/tasks/observability/logs/access-log/) they handle.

> [!NOTE]
> Git Bash on Windows changes `/dev/stdout` into another path. Run `export MSYS_NO_PATHCONV=1` first, or use PowerShell.

It takes about a minute. Istio runs in a namespace of its own, `istio-system`:

```bash
kubectl get pod -n istio-system
```

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-4ckxj      1/1     Running   0          37s
istiod-6695598564-ffz82   1/1     Running   0          37s
ztunnel-gj42b             1/1     Running   0          6s
```

* **`istiod`** is the control plane: it configures all the proxies.
* **`ztunnel`** is the shared proxy of ambient mode.
* **`istio-cni-node`** sends the traffic of the ambient pods to ztunnel.

## Create the Namespaces

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: sidecar
  labels:
    istio-injection: enabled
---
apiVersion: v1
kind: Namespace
metadata:
  name: ambient
  labels:
    istio.io/dataplane-mode: ambient
```

The label is the only difference between the two modes. `istio-injection` adds a sidecar to every new pod, and `istio.io/dataplane-mode` hands the traffic of the pods to ztunnel.

```bash
kubectl apply -f namespaces.yaml
```

## Run it

### Sidecar mode

Deploy both applications in the `sidecar` namespace, and wait until they are ready:

```bash
kubectl apply -n sidecar -f httpbin.yaml -f curl.yaml
kubectl wait -n sidecar --for=condition=Ready pod --all --timeout=120s
kubectl get pod -n sidecar
```

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-6859f58777-bbphv      2/2     Running   0          26s
httpbin-654df84766-lwt4x   2/2     Running   0          26s
```

`2/2` means two containers in each pod: the application and its sidecar. Now call `httpbin` from the `curl` pod. It answers with the headers it received:

```bash
kubectl exec -n sidecar deploy/curl -- curl -s http://httpbin:8000/headers
```

```text
{
  "headers": {
    "Accept": [
      "*/*"
    ],
    "Host": [
      "httpbin:8000"
    ],
    "User-Agent": [
      "curl/8.16.0"
    ],
    "X-Envoy-Attempt-Count": [
      "1"
    ],
    "X-Forwarded-Client-Cert": [
      "By=spiffe://cluster.local/ns/sidecar/sa/httpbin;Hash=498f968da79b7e68672d7cf7bdd7164406b15c1b5844dbf70a956007e73d7670;Subject=\"\";URI=spiffe://cluster.local/ns/sidecar/sa/curl"
    ],
    "X-Forwarded-Proto": [
      "http"
    ],
    "X-Request-Id": [
      "b23f94c9-2382-4d87-a1a3-d5c59217f696"
    ]
  }
}
```

The four headers that start with `X-` come from the sidecars. The one next to `httpbin` also logged the call, with the same request ID:

```bash
kubectl logs -n sidecar deploy/httpbin -c istio-proxy --tail=1
```

```text
[2026-12-27T20:32:38.340Z] "GET /headers HTTP/1.1" 200 - via_upstream - "-" 0 540 0 0 "-" "curl/8.16.0" "b23f94c9-2382-4d87-a1a3-d5c59217f696" "httpbin:8000" "10.244.0.8:8080" inbound|8080|| 127.0.0.6:48140 10.244.0.8:8080 10.244.0.9:57980 outbound_.8000_._.httpbin.sidecar.svc.cluster.local default
```

### Ambient mode

Deploy the same files in the `ambient` namespace:

```bash
kubectl apply -n ambient -f httpbin.yaml -f curl.yaml
kubectl wait -n ambient --for=condition=Ready pod --all --timeout=120s
kubectl get pod -n ambient
```

<!-- TODO: real output, from a PC with WSL kernel 6.6 or later -->

This time the pods show `1/1`: there is no second container. If they stay in `ContainerCreating`, check the [kernel version](#on-windows-update-wsl).

Make the same call:

```bash
kubectl exec -n ambient deploy/curl -- curl -s http://httpbin:8000/headers
```

<!-- TODO: real output -->

Only the three headers of `curl` itself arrive. ztunnel encrypts the call, but doesn't look inside it, so it doesn't add any headers. The proof that the call went through the mesh is in its log:

```bash
kubectl logs -n istio-system daemonset/ztunnel --tail=2
```

<!-- TODO: real output, and one sentence on src.identity and dst.identity -->

### Clean up

Delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

Or keep the cluster, and remove only the applications and Istio:

```bash
kubectl delete -f namespaces.yaml
istioctl uninstall --purge -y
kubectl delete namespace istio-system
```

In this tutorial you learned how to set up a local cluster with kind, install Istio once for both modes, and choose the mode of a namespace with a label. Next, the [hello world example](../istio-hello-world/README.md) looks at a call through the sidecars in detail, and adds a first routing rule. If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
