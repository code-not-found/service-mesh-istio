# Istio Ambient Hello World Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-ambient-hello-world/)._

This hello world example puts two small applications in an [Istio](https://istio.io/) service mesh, in [ambient mode](https://istio.io/latest/docs/overview/dataplane-modes/): the applications don't get a proxy next to them, but share one on their node. One application calls the other, in the same namespace of a local [Kubernetes](https://kubernetes.io/) cluster. We add the mesh in two steps, first the encryption and then the part that understands HTTP, and make the same call after each step. Then we add a first routing rule, without touching either application.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`). We add them to the mesh without restarting them, and see in the log of the shared proxy that the call between them is encrypted. Then we put a [waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/) in front of `httpbin`: a second proxy, which can read the HTTP. Last, we add an [`HTTPRoute`](https://gateway-api.sigs.k8s.io/reference/api-types/httproute/): an object with rules that say where a call goes, and what changes on the way. Ours takes a call to `/hello`, a path that `httpbin` doesn't have, and sends it to `/headers` instead.

## What You Need

* About 14 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md).

## What is Ambient Mode?

[Istio](https://istio.io/latest/docs/overview/what-is-istio/) is an open source **service mesh**: a layer that you add on top of your existing applications, to secure, route and monitor the calls between them. It does this with proxies that handle the calls. In sidecar mode, which the [sidecar hello world example](../istio-sidecar-hello-world/README.md) shows, every pod gets a proxy of its own. [Ambient mode](https://istio.io/latest/docs/ambient/overview/) leaves the pods as they are, and splits the work over two other proxies:

* **[ztunnel](https://istio.io/latest/docs/ambient/architecture/data-plane/)** runs once on every node, and is shared by all pods there. It encrypts the calls and knows who is calling, but doesn't read the HTTP inside them.
* **A [waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/)** does read the HTTP, so it can log paths and route calls. It is an [Envoy](https://www.envoyproxy.io/), like a sidecar, but in a pod of its own. You **only add one where you need it**.

```mermaid
flowchart LR
    subgraph consumer["curl pod"]
        curl["curl"]
    end
    z1["ztunnel<br/>(node of curl)"]
    subgraph waypoint["waypoint pod"]
        w["Envoy"]
    end
    z2["ztunnel<br/>(node of httpbin)"]
    subgraph provider["httpbin pod"]
        httpbin["httpbin"]
    end
    curl --> z1
    z1 --> w
    w --> z2
    z2 --> httpbin
```

We build this from left to right: first the ztunnels, then the waypoint between them.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* Gateway API 1.7
* kind 0.33

The example has one file per application, one for the waypoint and one for the route:

```text
istio-ambient-hello-world
├── curl.yaml
├── httpbin-http-route.yaml
├── httpbin.yaml
├── waypoint.yaml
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

All pods should be `Running`. We need all three parts here: `istiod`, which configures the proxies, `istio-cni-node`, which sets up the network rules that redirect the traffic of a pod to ztunnel, and `ztunnel` itself.

The local setup also installed the Gateway API, which we need for the waypoint and the route. And it turned on the [access log](https://istio.io/latest/docs/tasks/observability/logs/access-log/), so the waypoint logs the calls it handles.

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

It has no `Service`, because nobody calls it. It does have a `ServiceAccount` of its own, and here that one matters most: the consumer makes the call, and its identity shows who that is. We'll see it in the log of ztunnel later.

## Define the Waypoint

So far everything is plain Kubernetes. The last two files are for the mesh. The first one is the waypoint: a `Gateway`, one of the types of the [Gateway API](https://gateway-api.sigs.k8s.io/):

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: waypoint
spec:
  gatewayClassName: istio-waypoint
  listeners:
  - name: mesh
    port: 15008
    protocol: HBONE
```

* **`gatewayClassName: istio-waypoint`** tells Istio to run a waypoint for this `Gateway`. We don't write a `Deployment`: `istiod` creates it.
* **`HBONE`**, on port 15008, is the [encrypted tunnel](https://istio.io/latest/docs/ambient/architecture/hbone/) between ztunnel and the waypoint.

## Define the Route

The route is an [`HTTPRoute`](https://gateway-api.sigs.k8s.io/reference/api-types/httproute/), also from the Gateway API:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: httpbin
spec:
  parentRefs:
  - group: ""
    kind: Service
    name: httpbin
    port: 8000
  rules:
  - matches:
    - path:
        type: Exact
        value: /hello
    filters:
    - type: URLRewrite
      urlRewrite:
        path:
          type: ReplaceFullPath
          replaceFullPath: /headers
    backendRefs:
    - name: httpbin
      port: 8000
  - backendRefs:
    - name: httpbin
      port: 8000
```

* **`parentRefs`** says which calls the rules are for: the ones to our `httpbin` `Service`, on port 8000.
* **The first rule** matches the path `/hello`, and changes it to `/headers` before the call is sent.
* **The second rule** has no `matches`, so it takes every other path. Without it, only `/hello` would still work, and every other path would get a 404.

> [!NOTE]
> The sidecar example uses a `VirtualService` for the same route. In ambient mode, Istio calls the `VirtualService` [Alpha](https://istio.io/latest/docs/ambient/usage/l7-features/), and doesn't support using both for the same calls. So we use an `HTTPRoute` here.

## How it works

In [Run it](#run-it), we make the first calls without the mesh, the waypoint or the route. This diagram shows the last call, to `/hello`, with everything in place: both pods are in the mesh, the waypoint is running, and the route is there.

```mermaid
sequenceDiagram
    participant C as curl
    participant Z1 as ztunnel<br/>(node of curl)
    participant W as waypoint
    participant Z2 as ztunnel<br/>(node of httpbin)
    participant H as httpbin
    C->>Z1: GET http://httpbin:8000/hello
    Z1->>W: encrypted (mutual TLS)
    Note over W: HTTPRoute: /hello becomes /headers,<br/>then picks an httpbin pod
    W->>Z2: encrypted (mutual TLS)
    Z2->>H: GET /headers, on port 8080
    H-->>C: 200, back the same way
```

If both pods run on the same node, it is twice the same ztunnel. The call is still encrypted.

The route is applied by the waypoint, so on the side of the **provider**. A caller has to be in the mesh to be sent there: a pod outside the mesh goes straight to `httpbin`, and still gets a 404 for `/hello`.

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-ambient-hello-world
```

### Without the mesh

Create a namespace for this example. It keeps our applications apart from everything else on the cluster:

```bash
kubectl create namespace hello-world
```

If it already exists, you still have the sidecar example running: [clean that up](../istio-sidecar-hello-world/README.md#clean-up) first.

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
curl-c54f9f4cf-p87p4       1/1     Running   0          7s
httpbin-66858df76d-t2px7   1/1     Running   0          7s
```

`1/1` means that one of one containers is ready. Istio is installed, but these pods aren't in the mesh yet.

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

This is the response of `httpbin`, printed in our terminal. It received three headers, the ones that `curl` sends by default. For example, `User-Agent` shows the version of `curl` in our pod. Nothing was added on the way. If you get an error instead, `httpbin` is still starting: wait a second and try again.

> [!TIP]
> You can try other calls in the same way. The [go-httpbin site](https://httpbingo.org/) lists the paths you can call, and the [curl manual](https://curl.se/docs/manpage.html) all the options. The one we use, `-s`, hides the progress meter.

### Add the encryption

A label on the namespace adds its pods to the mesh:

```bash
kubectl label namespace hello-world istio.io/dataplane-mode=ambient
```

Check that the label is there. The `-L` option shows the value of a label in a column of its own. We ask for both labels that can add pods to the mesh, `istio-injection` for sidecars and `istio.io/dataplane-mode` for ambient mode:

```bash
kubectl get namespace hello-world -L istio-injection -L istio.io/dataplane-mode
```

`DATAPLANE-MODE` should say `ambient`. `ISTIO-INJECTION` stays empty, because we don't use sidecars here:

```text
NAME          STATUS   AGE   ISTIO-INJECTION   DATAPLANE-MODE
hello-world   Active   17s                     ambient
```

With sidecars, we now had to restart the applications. In ambient mode that isn't needed: `istio-cni-node` sees the label, and [adds the running pods](https://istio.io/latest/docs/ambient/architecture/traffic-redirection/) to the mesh. Look at the pods again:

```bash
kubectl get pod -n hello-world
```

They should be the same pods as before:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-p87p4       1/1     Running   0          19s
httpbin-66858df76d-t2px7   1/1     Running   0          19s
```

The names didn't change, and there is no second container: they still show `1/1`. Make the same call again:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s http://httpbin:8000/headers
```

The response should be the same as before:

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

`httpbin` doesn't notice any difference, because ztunnel doesn't change the HTTP. The proof that the call went through the mesh is in the log of ztunnel. This command shows the last 30 seconds, from all nodes:

```bash
kubectl logs -n istio-system -l app=ztunnel --since=30s
```

The output should have two lines like these. You may also see lines about ztunnel opening its ports in our pods:

```text
2026-12-29T05:56:08.595186Z	info	access	connection complete	src.addr=10.244.2.18:37440 src.workload="curl-c54f9f4cf-p87p4" src.namespace="hello-world" src.identity="spiffe://cluster.local/ns/hello-world/sa/curl" src.cluster="Kubernetes" dst.addr=10.244.2.17:15008 dst.hbone_addr=10.244.2.17:8080 dst.service="httpbin.hello-world.svc.cluster.local" dst.workload="httpbin-66858df76d-t2px7" dst.namespace="hello-world" dst.identity="spiffe://cluster.local/ns/hello-world/sa/httpbin" dst.cluster="Kubernetes" direction="inbound" bytes_sent=342 bytes_recv=83 duration="1ms"
2026-12-29T05:56:08.595407Z	info	access	connection complete	src.addr=10.244.2.18:33736 src.workload="curl-c54f9f4cf-p87p4" src.namespace="hello-world" src.identity="spiffe://cluster.local/ns/hello-world/sa/curl" src.cluster="Kubernetes" dst.addr=10.244.2.17:15008 dst.hbone_addr=10.244.2.17:8080 dst.service="httpbin.hello-world.svc.cluster.local" dst.workload="httpbin-66858df76d-t2px7" dst.namespace="hello-world" dst.identity="spiffe://cluster.local/ns/hello-world/sa/httpbin" dst.cluster="Kubernetes" direction="outbound" bytes_sent=83 bytes_recv=342 duration="4ms"
```

It is one call, seen twice. The `outbound` line is ztunnel taking the call over from `curl`, and the `inbound` line is ztunnel delivering it to `httpbin`:

* **`src.identity`** is who called: `…/sa/curl`, the `ServiceAccount` of our consumer.
* **`dst.identity`** is who answered: `…/sa/httpbin`, the `ServiceAccount` of our provider.
* **`dst.addr`** ends with port 15008, the encrypted tunnel. We didn't set that up: between two pods in the mesh, ztunnel [always uses it](https://istio.io/latest/docs/ambient/architecture/data-plane/).

There is no path in these lines, because ztunnel doesn't read the HTTP. For that we need the waypoint.

### Add the waypoint

Now we add the second proxy, the one that does read the HTTP. Create the waypoint:

```bash
kubectl apply -n hello-world -f waypoint.yaml
```

Wait until its pod runs:

```bash
kubectl rollout status -n hello-world deployment/waypoint
```

The last line should say that the waypoint is rolled out:

```text
deployment "waypoint" successfully rolled out
```

Look at the pods again:

```bash
kubectl get pod -n hello-world
```

There should now be three:

```text
NAME                        READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-p87p4        1/1     Running   0          35s
httpbin-66858df76d-t2px7    1/1     Running   0          35s
waypoint-6cfffcdb77-5l9zn   1/1     Running   0          7s
```

No calls go through it yet. A label on the `Service` changes that:

```bash
kubectl label -n hello-world service httpbin istio.io/use-waypoint=waypoint
```

Check this label too:

```bash
kubectl get service -n hello-world httpbin -L istio.io/use-waypoint
```

The last column should have the name of our waypoint:

```text
NAME      TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)    AGE   USE-WAYPOINT
httpbin   ClusterIP   10.96.223.224   <none>        8000/TCP   41s   waypoint
```

> [!WARNING]
> If the name in this label doesn't match a waypoint, you don't get an error: the calls [skip the waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/), and still arrive. So always check the log of the waypoint, as we do here.

Make the same call again:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s http://httpbin:8000/headers
```

The response should now have two more headers:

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
    "X-Forwarded-Proto": [
      "http"
    ],
    "X-Request-Id": [
      "8beb265d-fa7f-4d6c-9d00-d6200c6da193"
    ]
  }
}
```

The two headers that start with `X-` come from the waypoint. It logged the call as well:

```bash
kubectl logs -n hello-world deploy/waypoint --tail=1
```

The output should be a line like this:

```text
[2026-12-29T05:56:30.391Z] "GET /headers HTTP/1.1" 200 - via_upstream - "-" 0 267 3 2 "-" "curl/8.16.0" "8beb265d-fa7f-4d6c-9d00-d6200c6da193" "httpbin:8000" "envoy://connect_originate/10.244.2.17:8080" inbound-vip|8000|http|httpbin.hello-world.svc.cluster.local envoy://internal_client_address/ 10.96.223.224:8000 10.244.2.18:40770 - default
```

This line does have the path, `GET /headers`, and the same ID as the `X-Request-Id` that `httpbin` received: `8beb265d-…`.

It also says [`via_upstream`](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/response_code_details). It means that the `200` came from the upstream, the next stop of the call, and not from the waypoint itself. Here, the upstream is the `httpbin` pod.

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
date: Tue, 29 Dec 2026 05:56:36 GMT
content-length: 19
x-envoy-upstream-service-time: 0
server: istio-envoy
x-envoy-decorator-operation: httpbin.hello-world.svc.cluster.local:8000/*

404 page not found
```

Now we let Istio change the call on its way. The rule in our `HTTPRoute` doesn't add a `/hello` path to `httpbin`: it **rewrites the path**. When `curl` calls `/hello`, the waypoint changes that to `/headers`, a path that does exist, and then sends the call to `httpbin`.

Add the `HTTPRoute`:

```bash
kubectl apply -n hello-world -f httpbin-http-route.yaml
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
    "X-Envoy-Original-Path": [
      "/hello"
    ],
    "X-Forwarded-Proto": [
      "http"
    ],
    "X-Request-Id": [
      "6a3be07a-83c4-4c49-a333-4cdcd2be93c0"
    ]
  }
}
```

`curl` called `/hello`, and got the answer of `/headers`. The waypoint keeps the path that `curl` asked for in a new header, `X-Envoy-Original-Path`. We didn't change or restart either application: istiod sent the rule to the waypoint that is already running. If you still get the 404, wait a second and try again.

### Clean up

Delete the namespace, with everything in it, and keep the cluster with Istio:

```bash
kubectl delete namespace hello-world
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to add two applications to the mesh without restarting them, check in the log of ztunnel that a call between them is encrypted, and add a waypoint to route that call with an `HTTPRoute`. The [sidecar hello world example](../istio-sidecar-hello-world/README.md) does the same with sidecars, so you can compare both modes. Next, the [sidecar traffic interception example](../istio-sidecar-traffic-interception/README.md) shows how a call ends up in a sidecar, and what happens to it there.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
