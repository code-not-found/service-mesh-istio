# Istio Hello World Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-hello-world/)._

This hello world example puts two small applications in an [Istio](https://istio.io/) service mesh. Our `curl` pod calls our `httpbin` pod, in the same namespace of a local [Kubernetes](https://kubernetes.io/) cluster. We make the same call twice, first without Istio and then with it, and compare what arrives. Then we add a first routing rule, without touching either application.

## What You Will Build

A local cluster with a consumer (`curl`) and a provider (`httpbin`), each with an Istio sidecar next to it. The headers that `httpbin` receives, and the logs of the two sidecars, show that the call goes through the mesh. A `VirtualService` then gives `httpbin` a `/hello` path that the application itself doesn't have.

## What You Need

* About 9 minutes to read
* A favourite text editor or IDE
* [Docker](https://docs.docker.com/get-started/get-docker/), running
* [kind](https://kind.sigs.k8s.io/docs/user/quick-start/#installation), which runs a Kubernetes cluster in a Docker container
* [kubectl](https://kubernetes.io/docs/tasks/tools/), to talk to the cluster
* [istioctl](https://istio.io/latest/docs/setup/additional-setup/download-istio-release/) 1.32, to install Istio

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md).

## What is Istio?

When one application calls another, somebody has to encrypt the call, retry it when it fails, and log what happened. You can build that into every application. A **service mesh** does it outside the applications, in the network between them.

Istio is a service mesh for Kubernetes. In the mode we use here, it **puts a proxy next to every application**, in the same pod. That proxy is called a sidecar, and it is an [Envoy](https://www.envoyproxy.io/). All calls in and out of the application go through it. One central component, [istiod](https://istio.io/latest/docs/ops/deployment/architecture/#istiod), tells all the sidecars what to do.

```mermaid
flowchart LR
    istiod["istiod<br/>configures the sidecars"]
    subgraph consumer["curl pod"]
        curl["curl"] --> p1["sidecar<br/>(Envoy)"]
    end
    subgraph provider["httpbin pod"]
        p2["sidecar<br/>(Envoy)"] --> httpbin["httpbin"]
    end
    p1 -- "encrypted" --> p2
    istiod -.-> p1
    istiod -.-> p2
```

The applications don't know that the sidecar is there. To show this, we deploy two applications without Istio first, and add them to the mesh without changing them.

> [!NOTE]
> Istio also has an [ambient mode](https://istio.io/latest/docs/ambient/overview/), which works without sidecars. This tutorial uses sidecars.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.34
* kind 0.33

The example has one file per application, and one for the Istio rule:

```text
istio-hello-world
├── curl.yaml
├── httpbin-virtual-service.yaml
├── httpbin.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository. The Istio documentation uses the same two in many of its tasks. In older articles, the `curl` sample is called `sleep`.

## Istio Setup

Create a local cluster:

```bash
kind create cluster --name istio-hello-world --image kindest/node:v1.34.11
```

The `--image` option picks the Kubernetes version. Istio 1.32 [supports](https://istio.io/latest/docs/releases/supported-releases/) Kubernetes 1.33 to 1.37.

Then install Istio in it:

```bash
istioctl install --set profile=minimal --set meshConfig.accessLogFile=/dev/stdout -y
```

* `profile=minimal` installs only istiod. The default [profile](https://istio.io/latest/docs/setup/additional-setup/config-profiles/) adds a gateway for traffic from outside the cluster, which we don't need: our call stays inside.
* `meshConfig.accessLogFile=/dev/stdout` makes every sidecar [log the calls](https://istio.io/latest/docs/tasks/observability/logs/access-log/) it handles, so we can look at them later.

> [!NOTE]
> Git Bash on Windows changes `/dev/stdout` into another path. Run `export MSYS_NO_PATHCONV=1` first, or use PowerShell.

Istio runs in a namespace of its own, `istio-system`:

```bash
kubectl get pod -n istio-system
```

```text
NAME                      READY   STATUS    RESTARTS   AGE
istiod-5b75f9f98c-j8zdz   1/1     Running   0          30s
```

## Create the Provider

The provider is [go-httpbin](https://github.com/mccutchen/go-httpbin), a small web server made for testing HTTP clients. We use its `/headers` endpoint, which answers with the headers of the request it received. That makes it easy to see what the mesh adds.

```yaml
# Based on Istio's httpbin sample (Apache License 2.0):
# https://github.com/istio/istio/tree/1.32.2/samples/httpbin
apiVersion: v1
kind: ServiceAccount
metadata:
  name: httpbin
---
apiVersion: v1
kind: Service
metadata:
  name: httpbin
  labels:
    app: httpbin
spec:
  ports:
  - name: http
    port: 8000
    targetPort: 8080
  selector:
    app: httpbin
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: httpbin
spec:
  replicas: 1
  selector:
    matchLabels:
      app: httpbin
      version: v1
  template:
    metadata:
      labels:
        app: httpbin
        version: v1
    spec:
      serviceAccountName: httpbin
      containers:
      - name: httpbin
        image: docker.io/mccutchen/go-httpbin:v2.15.0
        ports:
        - containerPort: 8080
```

This is plain Kubernetes: nothing in the file mentions Istio. Two parts matter once the mesh is there:

* The **`ServiceAccount`** becomes the [identity](https://istio.io/latest/docs/concepts/security/#istio-identity) of the application in the mesh.
* The **port name** `http` tells Istio [which protocol](https://istio.io/latest/docs/ops/configuration/traffic-management/protocol-selection/) to expect.

## Create the Consumer

The consumer is a pod with the `curl` command in it. It sleeps, so that the pod keeps running and we can call `httpbin` from inside it.

```yaml
# Based on Istio's curl sample (Apache License 2.0):
# https://github.com/istio/istio/tree/1.32.2/samples/curl
apiVersion: v1
kind: ServiceAccount
metadata:
  name: curl
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: curl
spec:
  replicas: 1
  selector:
    matchLabels:
      app: curl
  template:
    metadata:
      labels:
        app: curl
    spec:
      terminationGracePeriodSeconds: 0
      serviceAccountName: curl
      containers:
      - name: curl
        image: docker.io/curlimages/curl:8.16.0
        command: ["/bin/sleep", "infinity"]
```

It has no `Service`, because nobody calls it.

## Create the Route

So far everything is plain Kubernetes. The last file is the only Istio one: a [`VirtualService`](https://istio.io/latest/docs/reference/config/networking/virtual-service/), which holds routing rules for calls to a host.

```yaml
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: httpbin
spec:
  hosts:
  - httpbin
  http:
  - match:
    - uri:
        exact: /hello
    rewrite:
      uri: /headers
    route:
    - destination:
        host: httpbin
  - route:
    - destination:
        host: httpbin
```

* **`hosts`** says which calls the rules are for: the ones to `httpbin`, the name of our Kubernetes `Service`. A `VirtualService` doesn't create a new address, so use a name that exists.
* **The first rule** matches the path `/hello`, and changes it to `/headers` before the call is sent.
* **The second rule** has no `match`, so it takes every other path. Without it, only `/hello` would still work.

There is no `gateways` field. The rules then apply to the sidecars in the mesh, which is what we want for a call between two pods. Many examples do have one, because they route traffic that comes in from outside the cluster.

> [!NOTE]
> Istio can also be configured with the [Kubernetes Gateway API](https://istio.io/latest/docs/tasks/traffic-management/ingress/gateway-api/), and plans to make that the default in the future. We use a `VirtualService` here, because you will still meet it in many existing examples.

## How it works

This is the call to `/hello`, once both pods have a sidecar and the route is there:

```mermaid
sequenceDiagram
    box curl pod
        participant C as curl
        participant P1 as sidecar
    end
    box httpbin pod
        participant P2 as sidecar
        participant H as httpbin
    end
    C->>P1: GET http://httpbin:8000/hello
    Note over P1: VirtualService: /hello becomes /headers,<br/>then picks an httpbin pod
    P1->>P2: GET /headers, encrypted (mutual TLS)
    Note over P2: checks who is calling,<br/>and adds it as a header
    P2->>H: GET /headers, on port 8080
    H-->>P2: 200, with the headers it received
    P2-->>P1: 200, encrypted
    P1-->>C: 200
```

`curl` still calls `http://httpbin:8000`, the name and port of the Kubernetes `Service`. Its sidecar takes the call over on the way out, and applies the route. So the rule works on the side of the **caller**: a pod without a sidecar still gets a 404 for `/hello`.

## Run it

### Without the mesh

Deploy both applications, and wait until they are `Running`:

```bash
kubectl apply -f httpbin.yaml -f curl.yaml
kubectl get pod
```

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-6859f58777-77wsh      1/1     Running   0          10s
httpbin-654df84766-bfj99   1/1     Running   0          10s
```

`1/1` means that one of one containers is ready. Istio is installed, but these pods have no sidecar. Call `httpbin` from the `curl` pod:

```bash
kubectl exec deploy/curl -- curl -s http://httpbin:8000/headers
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
    ]
  }
}
```

`httpbin` received three headers, all from `curl` itself.

### With the mesh

A label on the namespace tells Istio to add a sidecar to its pods:

```bash
kubectl label namespace default istio-injection=enabled
```

This changes nothing for the pods that are already running: Istio [adds the sidecar when a pod is created](https://istio.io/latest/docs/setup/additional-setup/sidecar-injection/#automatic-sidecar-injection). So restart both applications to get new pods:

```bash
kubectl rollout restart deployment/httpbin deployment/curl
kubectl get pod
```

```text
NAME                     READY   STATUS    RESTARTS   AGE
curl-575564bfc4-pw6jv    2/2     Running   0          18s
httpbin-8d5897b9-mzzcm   2/2     Running   0          18s
```

The old pods can stay in the list for up to half a minute. The new ones show `2/2`: the application and its sidecar. Make the same call again:

```bash
kubectl exec deploy/curl -- curl -s http://httpbin:8000/headers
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
      "By=spiffe://cluster.local/ns/default/sa/httpbin;Hash=511f740b3a5b54dcb08b16c19208e778bd6a9dc6677a4e35465f373b9ad6e910;Subject=\"\";URI=spiffe://cluster.local/ns/default/sa/curl"
    ],
    "X-Forwarded-Proto": [
      "http"
    ],
    "X-Request-Id": [
      "b77c2ecf-d438-48ee-94d0-547a273f7852"
    ]
  }
}
```

The files and the command are the same, but four headers were added on the way. The interesting one is [`X-Forwarded-Client-Cert`](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/headers#x-forwarded-client-cert). The sidecars encrypted the call with [mutual TLS](https://istio.io/latest/docs/concepts/security/#mutual-tls-authentication), so both sides showed a certificate:

* `URI=…/sa/curl` is who called: the `ServiceAccount` of our consumer.
* `By=…/sa/httpbin` is who answered: the `ServiceAccount` of our provider.

### Follow the call

Each sidecar is a container with the name `istio-proxy`, and logged the call. First the one next to `curl`:

```bash
kubectl logs deploy/curl -c istio-proxy --tail=1
```

```text
[2026-12-27T14:48:58.932Z] "GET /headers HTTP/1.1" 200 - via_upstream - "-" 0 540 6 6 "-" "curl/8.16.0" "b77c2ecf-d438-48ee-94d0-547a273f7852" "httpbin:8000" "10.244.0.9:8080" outbound|8000||httpbin.default.svc.cluster.local 10.244.0.8:56020 10.96.239.201:8000 10.244.0.8:52516 - default
```

Then the one next to `httpbin`:

```bash
kubectl logs deploy/httpbin -c istio-proxy --tail=1
```

```text
[2026-12-27T14:48:58.935Z] "GET /headers HTTP/1.1" 200 - via_upstream - "-" 0 540 0 0 "-" "curl/8.16.0" "b77c2ecf-d438-48ee-94d0-547a273f7852" "httpbin:8000" "10.244.0.9:8080" inbound|8080|| 127.0.0.6:40060 10.244.0.9:8080 10.244.0.8:56020 outbound_.8000_._.httpbin.default.svc.cluster.local default
```

It is one call, seen twice: both lines have the same ID, `b77c2ecf-…`, which is also the `X-Request-Id` that `httpbin` received. It leaves the first pod as `outbound`, and enters the second one as `inbound`.

### Add the route

`httpbin` has no `/hello` path. Try it, with `-i` to see the status:

```bash
kubectl exec deploy/curl -- curl -s -i http://httpbin:8000/hello
```

```text
HTTP/1.1 404 Not Found
access-control-allow-credentials: true
access-control-allow-origin: *
content-type: text/plain; charset=utf-8
x-content-type-options: nosniff
date: Sun, 27 Dec 2026 14:49:01 GMT
content-length: 19
x-envoy-upstream-service-time: 4
server: envoy

404 page not found
```

Add the `VirtualService`, and make the call again:

```bash
kubectl apply -f httpbin-virtual-service.yaml
kubectl exec deploy/curl -- curl -s http://httpbin:8000/hello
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
    "X-Envoy-Original-Path": [
      "/hello"
    ],
    "X-Forwarded-Client-Cert": [
      "By=spiffe://cluster.local/ns/default/sa/httpbin;Hash=511f740b3a5b54dcb08b16c19208e778bd6a9dc6677a4e35465f373b9ad6e910;Subject=\"\";URI=spiffe://cluster.local/ns/default/sa/curl"
    ],
    "X-Forwarded-Proto": [
      "http"
    ],
    "X-Request-Id": [
      "dcee9fda-76bf-437f-89c5-31503ef2c61c"
    ]
  }
}
```

The call to `/hello` now gets the answer of `/headers`. We didn't restart anything: istiod sent the rule to the sidecars that are already running. The sidecar also keeps the path that `curl` asked for, in `X-Envoy-Original-Path`. If you still get the 404, wait a second and try again.

### Clean up

Delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-hello-world
```

In this tutorial you learned how to install Istio on a local cluster, add two applications to the mesh with a label and a restart, check that a call between them goes through both sidecars, and route that call with a `VirtualService`. If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
