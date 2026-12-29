# Istio Sidecar Hello World Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-sidecar-hello-world/)._

This hello world example puts two small applications in an [Istio](https://istio.io/) service mesh, in [sidecar mode](https://istio.io/latest/docs/overview/dataplane-modes/): each application gets a proxy next to it, the sidecar. One application calls the other, in the same namespace of a local [Kubernetes](https://kubernetes.io/) cluster. We make the same call twice, first without Istio and then with it, and compare what arrives. Then we add a first routing rule, without touching either application.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`), each with an Istio sidecar next to it. The headers that `httpbin` receives, and the logs of the two sidecars, show that the call goes through the mesh. Then we add a [`VirtualService`](https://istio.io/latest/docs/concepts/traffic-management/#virtual-services): an Istio object with rules that say where a call goes, and what changes on the way. Ours takes a call to `/hello`, a path that `httpbin` doesn't have, and sends it to `/headers` instead.

## What You Need

* About 12 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md).

## What is Istio?

[Istio](https://istio.io/latest/docs/overview/what-is-istio/) is an open source **service mesh**: a layer that you add on top of your existing applications, to secure, route and monitor the calls between them. You need few or no changes in the applications themselves.

Istio does this with proxies that handle the calls. In sidecar mode, the one we use here, it **puts a proxy next to every application**, in the same pod. That proxy is called the sidecar, and it is an [Envoy](https://www.envoyproxy.io/). All calls in and out of the application go through it. One central component, [istiod](https://istio.io/latest/docs/ops/deployment/architecture/#istiod), tells all the sidecars what to do.

```mermaid
flowchart LR
    istiod["istiod<br/>configures the sidecars"]
    subgraph consumer["curl pod"]
        curl["curl"] --> p1["sidecar<br/>(Envoy)"]
    end
    subgraph provider["httpbin pod"]
        p2["sidecar<br/>(Envoy)"] --> httpbin["httpbin"]
    end
    p1 --> p2
    istiod -.-> p1
    istiod -.-> p2
```

The applications don't know that the sidecar is there. To show this, we deploy two applications without Istio first, and add them to the mesh without changing them.

> [!NOTE]
> Istio also has an [ambient mode](https://istio.io/latest/docs/ambient/overview/), which works without sidecars. The [ambient hello world example](../istio-ambient-hello-world/README.md) does the same as this tutorial in that mode.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* kind 0.33

The example has one file per application, and one for the Istio rule:

```text
istio-sidecar-hello-world
├── curl.yaml
├── httpbin-virtual-service.yaml
├── httpbin.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository. The Istio documentation uses the same two in many of its tasks.

We first go through the files, and deploy them in [Run it](#run-it). They don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. Then check that Istio is running:

```bash
kubectl get pod -n istio-system
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-6nmhh      1/1     Running   0          80s
istio-cni-node-8brwp      1/1     Running   0          80s
istio-cni-node-sln6v      1/1     Running   0          80s
istiod-59cf577bbb-zn6g9   1/1     Running   0          80s
ztunnel-8dl9t             1/1     Running   0          46s
ztunnel-dd4ht             1/1     Running   0          46s
ztunnel-h4ndn             1/1     Running   0          46s
```

All pods should be `Running`. We need two of them here: `istiod`, which configures the sidecars, and `istio-cni-node`, which sets up the network rules that redirect the traffic of a pod to its sidecar. `ztunnel` is only for ambient mode.

The local setup also turned on the [access log](https://istio.io/latest/docs/tasks/observability/logs/access-log/): every sidecar logs the calls it handles, so we can look at them later.

## Define the Provider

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

This is plain Kubernetes: nothing in the file mentions Istio.

A `Service` is a fixed name and address in front of the pods of an application. It receives a call on one port, and passes it on to a port of a pod. That is why there are two port numbers:

* **`port: 8000`** is the port of the `Service`. The consumer calls this one: `http://httpbin:8000`.
* **`targetPort: 8080`** is the port of the pod. This is where the application listens.

So a call to port 8000 of the `Service` ends up at port 8080 of a pod. The two belong together because they are in the same item of the `ports` list, and the numbers can also be the same. The `selector` says which pods the `Service` passes its calls to: those with the label `app: httpbin`.

Two other parts matter once the mesh is there:

* The **`ServiceAccount`** becomes the [identity](https://istio.io/latest/docs/concepts/security/#istio-identity) of the application in the mesh.
* The **name of the port**, `http`, tells Istio [which protocol](https://istio.io/latest/docs/ops/configuration/traffic-management/protocol-selection/) to expect.

## Define the Consumer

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

It has no `Service`, because nobody calls it. It does have a `ServiceAccount` of its own, and here that one matters most: the consumer makes the call, so its identity tells `httpbin` who is calling. We'll see it in the headers later.

## Define the Route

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

> [!NOTE]
> Istio can also be configured with the [Kubernetes Gateway API](https://istio.io/latest/docs/tasks/traffic-management/ingress/gateway-api/), and plans to make that the default in the future. We use a `VirtualService` here, because you will still meet it in many existing examples.

## How it works

In [Run it](#run-it), we make the first calls without Istio, or without the route. This diagram shows the last call, to `/hello`, with everything in place: both pods have a sidecar, and the route is there.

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

Kubernetes picks a worker node for each pod, so both pods can run on the same one. The call still goes through both sidecars.

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-sidecar-hello-world
```

### Without the mesh

Create a namespace for this example. It keeps our applications apart from everything else on the cluster:

```bash
kubectl create namespace hello-world
```

Deploy both applications in it. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl apply -n hello-world -f httpbin.yaml -f curl.yaml
```

Then look at the pods. If they aren't `Running` yet, wait a few seconds and try again:

```bash
kubectl get pod -n hello-world
```

You should see two pods:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-d7wbx       1/1     Running   0          8s
httpbin-66858df76d-mvpfs   1/1     Running   0          8s
```

`1/1` means that one of one containers is ready. Istio is installed, but these pods have no sidecar.

Now make the first call, from the consumer to the provider. With `kubectl exec` we run a command inside a pod: here, the `curl` command in the `curl` pod. It sends an HTTP request to `httpbin`, on the path `/headers`. That path tells `httpbin` to send back all the headers it received:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s http://httpbin:8000/headers
```

The output should look like this:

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

This is the response of `httpbin`, printed in our terminal. It received three headers, the ones that `curl` sends by default. For example, `User-Agent` shows the version of `curl` in our pod. Nothing was added on the way.

> [!TIP]
> You can try other calls in the same way. The [go-httpbin site](https://httpbingo.org/) lists the paths you can call, and the [curl manual](https://curl.se/docs/manpage.html) all the options. The one we use, `-s`, hides the progress meter.

### With the mesh

A label on the namespace tells Istio to add a sidecar to its pods:

```bash
kubectl label namespace hello-world istio-injection=enabled
```

Check that the label is there. The `-L` option shows the value of a label in a column of its own. We ask for both labels that can add pods to the mesh, `istio-injection` for sidecars and `istio.io/dataplane-mode` for ambient mode:

```bash
kubectl get namespace hello-world -L istio-injection -L istio.io/dataplane-mode
```

`ISTIO-INJECTION` should say `enabled`. `DATAPLANE-MODE` stays empty, because we don't use ambient mode here:

```text
NAME          STATUS   AGE   ISTIO-INJECTION   DATAPLANE-MODE
hello-world   Active   40s   enabled
```

The label changes nothing for the pods that are already running: Istio [adds the sidecar when a pod is created](https://istio.io/latest/docs/setup/additional-setup/sidecar-injection/#automatic-sidecar-injection). So restart both applications. Kubernetes then replaces their pods with new ones, and those do get a sidecar:

```bash
kubectl rollout restart -n hello-world deployment/httpbin deployment/curl
```

Look at the pods again:

```bash
kubectl get pod -n hello-world
```

Both pods should now show `2/2`:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-5ddd594778-njjqs      2/2     Running   0          8s
httpbin-86f4bd6d45-m96rc   2/2     Running   0          8s
```

The old pods can stay in the list for up to half a minute. The new ones show `2/2`: the application and its sidecar. Make the same call again:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s http://httpbin:8000/headers
```

This time, the response should have more headers:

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
      "By=spiffe://cluster.local/ns/hello-world/sa/httpbin;Hash=87eca2478f3ad115640132ffa00a1aa48454f5de7083748376f603d54e4f5bd7;Subject=\"\";URI=spiffe://cluster.local/ns/hello-world/sa/curl"
    ],
    "X-Forwarded-Proto": [
      "http"
    ],
    "X-Request-Id": [
      "5ae01df0-9257-456f-97f3-2fe56d229e2b"
    ]
  }
}
```

The files and the command are the same, but four headers were added on the way. The interesting one is [`X-Forwarded-Client-Cert`](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/headers#x-forwarded-client-cert). The sidecars encrypted the call with [mutual TLS](https://istio.io/latest/docs/concepts/security/#mutual-tls-authentication), so both sides showed a certificate. We didn't set that up: between two sidecars, Istio [does it by default](https://istio.io/latest/docs/tasks/security/authentication/authn-policy/#auto-mutual-tls). The header shows both sides:

* `URI=…/sa/curl` is who called: the `ServiceAccount` of our consumer.
* `By=…/sa/httpbin` is who answered: the `ServiceAccount` of our provider.

### Follow the call

Each sidecar is a container with the name `istio-proxy`, and logged the call. First the one next to `curl`:

```bash
kubectl logs -n hello-world deploy/curl -c istio-proxy --tail=1
```

The output should be a line like this:

```text
[2026-12-29T06:00:11.688Z] "GET /headers HTTP/1.1" 200 - via_upstream - "-" 0 548 8 7 "-" "curl/8.16.0" "5ae01df0-9257-456f-97f3-2fe56d229e2b" "httpbin:8000" "10.244.2.22:8080" outbound|8000||httpbin.hello-world.svc.cluster.local 10.244.2.23:42472 10.96.206.236:8000 10.244.2.23:34724 - default
```

Then the one next to `httpbin`:

```bash
kubectl logs -n hello-world deploy/httpbin -c istio-proxy --tail=1
```

This should be a line about the same call:

```text
[2026-12-29T06:00:11.692Z] "GET /headers HTTP/1.1" 200 - via_upstream - "-" 0 548 1 0 "-" "curl/8.16.0" "5ae01df0-9257-456f-97f3-2fe56d229e2b" "httpbin:8000" "10.244.2.22:8080" inbound|8080|| 127.0.0.6:51048 10.244.2.22:8080 10.244.2.23:42472 outbound_.8000_._.httpbin.hello-world.svc.cluster.local default
```

It is one call, seen twice: both lines have the same ID, `5ae01df0-…`, which is also the `X-Request-Id` that `httpbin` received. It leaves the first pod as `outbound`, to port 8000 of the `Service`, and enters the second one as `inbound`, on port 8080 of the pod.

Both lines also say [`via_upstream`](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/response_code_details). It means that the `200` came from the upstream, the next stop of the call, and not from the sidecar itself. For the first sidecar, the upstream is the `httpbin` pod, where the second sidecar takes the call over. For that one, it is the `httpbin` application.

### Add the route

So far we called `/headers`, a path that `httpbin` has. It has no `/hello` path, so a call to that one should fail with `404 Not Found`. Try it, with `-i` to see the status of the response too:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s -i http://httpbin:8000/hello
```

The first line should show the 404:

```text
HTTP/1.1 404 Not Found
access-control-allow-credentials: true
access-control-allow-origin: *
content-type: text/plain; charset=utf-8
x-content-type-options: nosniff
date: Tue, 29 Dec 2026 06:00:36 GMT
content-length: 19
x-envoy-upstream-service-time: 3
server: envoy

404 page not found
```

Now we let Istio change the call on its way. The rule in our `VirtualService` doesn't add a `/hello` path to `httpbin`: it **rewrites the path**. When `curl` calls `/hello`, its sidecar changes that to `/headers`, a path that does exist, and then sends the call to `httpbin`.

Add the `VirtualService`:

```bash
kubectl apply -n hello-world -f httpbin-virtual-service.yaml
```

Then make the same call again, without `-i` this time:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s http://httpbin:8000/hello
```

Instead of the 404, you should now see the headers:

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
      "By=spiffe://cluster.local/ns/hello-world/sa/httpbin;Hash=87eca2478f3ad115640132ffa00a1aa48454f5de7083748376f603d54e4f5bd7;Subject=\"\";URI=spiffe://cluster.local/ns/hello-world/sa/curl"
    ],
    "X-Forwarded-Proto": [
      "http"
    ],
    "X-Request-Id": [
      "1ea1e873-4402-4488-94f0-755e61114a17"
    ]
  }
}
```

`curl` called `/hello`, and got the answer of `/headers`. The sidecar keeps the path that `curl` asked for in a new header, `X-Envoy-Original-Path`. We didn't change or restart either application: istiod sent the rule to the sidecars that are already running. If you still get the 404, wait a second and try again.

### Clean up

Delete the namespace, with everything in it, and keep the cluster with Istio:

```bash
kubectl delete namespace hello-world
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to add two applications to the mesh with a label and a restart, check that a call between them goes through both sidecars, and route that call with a `VirtualService`. Next, the [ambient hello world example](../istio-ambient-hello-world/README.md) does the same without sidecars.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
