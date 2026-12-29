# Istio Ambient Hello World Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-ambient-hello-world/)._

This hello world example adds two small applications to an [Istio](https://istio.io/) service mesh in [ambient mode](https://istio.io/latest/docs/ambient/overview/), which works without sidecars. Our `curl` pod calls our `httpbin` pod, in the same namespace of a local [Kubernetes](https://kubernetes.io/) cluster. We add the mesh in two steps, first the encryption and then the part that understands HTTP, and look at the same call after each step.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`). We add them to the mesh without restarting them, and put a waypoint in front of `httpbin`. An `HTTPRoute` then gives `httpbin` a `/hello` path that the application itself doesn't have.

## What You Need

* About 9 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md).

## What is Ambient Mode?

A service mesh takes work such as encryption, logging and routing out of your applications, and does it in the network between them. The [sidecar hello world example](../istio-sidecar-hello-world/README.md) explains this, and puts a proxy in **every pod**. Ambient mode leaves the pods as they are, and splits the work over two other proxies:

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
    z1 -- "encrypted" --> w
    w -- "encrypted" --> z2
    z2 --> httpbin
```

We build this from left to right: first the ztunnels, then the waypoint between them.

## General Project Overview

Tools used:

* kind 0.33
* Kubernetes 1.36
* Gateway API 1.7
* Istio 1.32

```text
istio-ambient-hello-world
├── curl.yaml
├── httpbin-http-route.yaml
├── httpbin.yaml
├── waypoint.yaml
└── README.md
```

`curl.yaml` and `httpbin.yaml` are the same files as in the [sidecar hello world example](../istio-sidecar-hello-world/README.md#define-the-provider), which explains them. They are plain Kubernetes, with nothing about Istio in them.

## Define the Waypoint

A waypoint is a `Gateway`, one of the types of the [Gateway API](https://gateway-api.sigs.k8s.io/):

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

This is the call to `/hello`, once the waypoint and the route are there:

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

Create a namespace for this example:

```bash
kubectl create namespace hello-world
```

If it already exists, you still have the sidecar example running: [clean that up](../istio-sidecar-hello-world/README.md#clean-up) first.

Deploy both applications in it. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl apply -n hello-world -f httpbin.yaml -f curl.yaml
```

Wait until both pods are ready:

```bash
kubectl wait -n hello-world --for=condition=Ready pod --all --timeout=120s
```

Then look at them:

```bash
kubectl get pod -n hello-world
```

You should see two pods:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-dk26g       1/1     Running   0          1s
httpbin-66858df76d-k7fk2   1/1     Running   0          1s
```

Call `httpbin` from the `curl` pod. It answers with the headers it received:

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

These three headers all come from `curl` itself. If you get an error instead, `httpbin` is still starting: wait a second and try again.

### Add the encryption

A label on the namespace adds its pods to the mesh:

```bash
kubectl label namespace hello-world istio.io/dataplane-mode=ambient
```

Look at the pods again:

```bash
kubectl get pod -n hello-world
```

The output should look like this:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-dk26g       1/1     Running   0          3s
httpbin-66858df76d-k7fk2   1/1     Running   0          3s
```

These are the **same pods as before**: same names, still `1/1`, and no restart. With sidecars, we had to restart them. Make the same call again:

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
2026-12-29T05:37:50.986166Z	info	access	connection complete	src.addr=10.244.2.11:58336 src.workload="curl-c54f9f4cf-dk26g" src.namespace="hello-world" src.identity="spiffe://cluster.local/ns/hello-world/sa/curl" src.cluster="Kubernetes" dst.addr=10.244.2.10:15008 dst.hbone_addr=10.244.2.10:8080 dst.service="httpbin.hello-world.svc.cluster.local" dst.workload="httpbin-66858df76d-k7fk2" dst.namespace="hello-world" dst.identity="spiffe://cluster.local/ns/hello-world/sa/httpbin" dst.cluster="Kubernetes" direction="inbound" bytes_sent=342 bytes_recv=83 duration="1ms"
2026-12-29T05:37:50.986379Z	info	access	connection complete	src.addr=10.244.2.11:36830 src.workload="curl-c54f9f4cf-dk26g" src.namespace="hello-world" src.identity="spiffe://cluster.local/ns/hello-world/sa/curl" src.cluster="Kubernetes" dst.addr=10.244.2.10:15008 dst.hbone_addr=10.244.2.10:8080 dst.service="httpbin.hello-world.svc.cluster.local" dst.workload="httpbin-66858df76d-k7fk2" dst.namespace="hello-world" dst.identity="spiffe://cluster.local/ns/hello-world/sa/httpbin" dst.cluster="Kubernetes" direction="outbound" bytes_sent=83 bytes_recv=342 duration="4ms"
```

It is one call, seen twice. The `outbound` line is ztunnel taking the call over from `curl`, and the `inbound` line is ztunnel delivering it to `httpbin`:

* **`src.identity`** is who called: `…/sa/curl`, the `ServiceAccount` of our consumer.
* **`dst.identity`** is who answered: `…/sa/httpbin`, the `ServiceAccount` of our provider.
* **`dst.addr`** ends with port 15008, the encrypted tunnel.

There is no path in these lines, because ztunnel doesn't read the HTTP. For that we need the waypoint.

### Add the waypoint

Create the waypoint:

```bash
kubectl apply -n hello-world -f waypoint.yaml
```

Wait until its pod runs:

```bash
kubectl rollout status -n hello-world deployment/waypoint
```

The last line should say that the waypoint is rolled out:

```text
Waiting for deployment "waypoint" rollout to finish: 0 of 1 updated replicas are available...
deployment "waypoint" successfully rolled out
```

Look at the pods again:

```bash
kubectl get pod -n hello-world
```

There should now be three:

```text
NAME                        READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-dk26g        1/1     Running   0          10s
httpbin-66858df76d-k7fk2    1/1     Running   0          10s
waypoint-6cfffcdb77-hknwk   1/1     Running   0          2s
```

No calls go through it yet. A label on the `Service` changes that:

```bash
kubectl label -n hello-world service httpbin istio.io/use-waypoint=waypoint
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
      "4ce504e8-1bbf-4344-bc03-9d8c7fd551e5"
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
[2026-12-29T05:37:57.596Z] "GET /headers HTTP/1.1" 200 - via_upstream - "-" 0 267 2 2 "-" "curl/8.16.0" "4ce504e8-1bbf-4344-bc03-9d8c7fd551e5" "httpbin:8000" "envoy://connect_originate/10.244.2.10:8080" inbound-vip|8000|http|httpbin.hello-world.svc.cluster.local envoy://internal_client_address/ 10.96.209.69:8000 10.244.2.11:58962 - default
```

This line does have the path, `GET /headers`, and the same ID as the `X-Request-Id` that `httpbin` received: `4ce504e8-…`.

### Add the route

`httpbin` has no `/hello` path. Try it, with `-i` to see the status:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s -i http://httpbin:8000/hello
```

The answer should be a 404:

```text
HTTP/1.1 404 Not Found
access-control-allow-credentials: true
access-control-allow-origin: *
content-type: text/plain; charset=utf-8
x-content-type-options: nosniff
date: Tue, 29 Dec 2026 05:37:59 GMT
content-length: 19
x-envoy-upstream-service-time: 0
server: istio-envoy
x-envoy-decorator-operation: httpbin.hello-world.svc.cluster.local:8000/*

404 page not found
```

Add the `HTTPRoute`:

```bash
kubectl apply -n hello-world -f httpbin-http-route.yaml
```

Then make the call again:

```bash
kubectl exec -n hello-world deploy/curl -- curl -s http://httpbin:8000/hello
```

The output should now look like this:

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
      "0b545deb-0c8d-4a87-9845-288da157b14b"
    ]
  }
}
```

The call to `/hello` now gets the answer of `/headers`. The waypoint keeps the path that `curl` asked for in `X-Envoy-Original-Path`. If you still get the 404, wait a second and try again.

### Clean up

Delete the namespace, with everything in it, and keep the cluster with Istio:

```bash
kubectl delete namespace hello-world
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to add two applications to the mesh without restarting them, check in the log of ztunnel that a call between them is encrypted, and add a waypoint to route that call with an `HTTPRoute`. The [sidecar hello world example](../istio-sidecar-hello-world/README.md) does the same with sidecars, so you can compare both modes.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
