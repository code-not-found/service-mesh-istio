# Istio Access Logs Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-access-logs/)._

This example shows how to find out why a call was refused, with the access logs of [Istio](https://istio.io/). We block a call with an `AuthorizationPolicy`, get the answer `RBAC: access denied`, and look up in the log which policy did it. We do this in both [modes of Istio](https://istio.io/latest/docs/overview/dataplane-modes/), sidecar and ambient, because the reason is in another log each time.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`). We protect the provider with an [`AuthorizationPolicy`](https://istio.io/latest/docs/reference/config/security/authorization-policy/): an Istio object with rules that say who may call an application, and how. Our policy forgets about `curl`. We find that in the log, repair it, and then compare it with other refused calls.

## What You Need

* About 19 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar](../istio-sidecar-hello-world/README.md) or the [ambient](../istio-ambient-hello-world/README.md) hello world example.

## Who Writes the Access Log?

The calls in the mesh go through the proxies of Istio, and **a proxy can write a line in its log for every call**: who was called, what the answer was, and how long it took. That is the [access log](https://istio.io/latest/docs/tasks/observability/logs/access-log/). The applications don't have to do anything for it. There are three kinds of proxies in this example:

* **Sidecar**: runs next to an application, in the same pod. This is the proxy of sidecar mode.
* **[ztunnel](https://istio.io/latest/docs/ambient/overview/#ztunnel)**: runs once on every node, and is shared by the pods there. This is the proxy of ambient mode.
* **[Waypoint](https://istio.io/latest/docs/ambient/overview/#waypoint-proxies)**: runs in a pod of its own, in ambient mode. You only add one where you need it.

The sidecar and the waypoint are **the same program**: [Envoy](https://www.envoyproxy.io/), an open source proxy that Istio uses in different places. **ztunnel is not an Envoy**, but a program of its own, made for ambient mode. That matters for the log. Envoy reads HTTP, so it writes a line for every request. ztunnel doesn't, so it writes a line for every connection, in a format of its own.

The proxies are also the ones that refuse calls. So when a policy blocks a call, the application never sees it, and has nothing in its own log. **The reason is only in the log of the proxy that refused the call**, and which one that is depends on the mode:

| Proxy | Program | One line for every | Refuses a call with |
| --- | --- | --- | --- |
| **Sidecar** of the application that is called | Envoy | HTTP request | `403`, and the text `RBAC: access denied` |
| **ztunnel**, in ambient mode | Its own, not Envoy | Connection | A closed connection: it doesn't read HTTP, so it can't send a `403` |
| **Waypoint**, in ambient mode | Envoy | HTTP request | `403`, and the text `RBAC: access denied` |

RBAC stands for role-based access control. It is the name of the [part of Envoy](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/rbac_filter) that checks the policies.

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* Gateway API 1.7
* kind 0.33

The example has one file per application, and one per object for the mesh:

```text
istio-access-logs
├── curl.yaml
├── httpbin-allow-policy.yaml
├── httpbin-deny-policy.yaml
├── httpbin-waypoint-policy.yaml
├── httpbin.yaml
├── telemetry.yaml
├── waypoint.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository.

We first go through the files, and deploy them in [Run it](#run-it). They don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. Then check that Istio is running:

```bash
kubectl get pod -n istio-system
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-mw66b      1/1     Running   0          50s
istio-cni-node-qzqzs      1/1     Running   0          50s
istio-cni-node-vml26      1/1     Running   0          50s
istiod-59cf577bbb-8l5pj   1/1     Running   0          50s
ztunnel-8hlp2             1/1     Running   0          10s
ztunnel-d5wtf             1/1     Running   0          10s
ztunnel-wdvc2             1/1     Running   0          10s
```

All pods should be `Running`. The local setup also installed the [Gateway API](https://gateway-api.sigs.k8s.io/), which we need for the waypoint.

Sidecars and waypoints **don't write an access log by default**. The local setup turned it on for the whole mesh, with this option of `istioctl install`: `meshConfig.accessLogFile=/dev/stdout`. ztunnel always writes one.

## Define the Provider

The provider is [go-httpbin](https://github.com/mccutchen/go-httpbin), a small web server made for testing HTTP clients. We use it because the caller can choose the answer: `/status/403` answers with a 403 of its own.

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

This is plain Kubernetes: nothing in the file mentions Istio. The `Service` receives calls on port 8000, and passes them on to port 8080 of the pod. The name of the port, `http`, tells Istio [which protocol](https://istio.io/latest/docs/ops/configuration/traffic-management/protocol-selection/) to expect.

## Define the Consumer

The consumer is a pod with the `curl` command in it. It sleeps, so that the pod keeps running and we can make calls from inside it.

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

The [`ServiceAccount`](https://kubernetes.io/docs/concepts/security/service-accounts/) matters here. In the mesh, it is the identity of the application: a policy doesn't look at the name of the pod, but at its service account.

## Define the Policies

The first policy says who may call `httpbin`:

```yaml
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata:
  name: httpbin-allow
spec:
  selector:
    matchLabels:
      app: httpbin
  action: ALLOW
  rules:
  - from:
    - source:
        serviceAccounts: ["shop"]
```

* **`selector`** picks the pods that the policy protects, by their labels.
* **`action: ALLOW`** lets the calls through that match a rule. As soon as an application has a policy like this, [every other call is refused](https://istio.io/latest/docs/concepts/security/#implicit-enablement).
* **`serviceAccounts`** has the callers. Only `shop` is there, an application that we don't even have. `curl` isn't: that is the mistake we look for.

The second one refuses a kind of call, whoever makes it:

```yaml
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata:
  name: httpbin-deny
spec:
  selector:
    matchLabels:
      app: httpbin
  action: DENY
  rules:
  - to:
    - operation:
        ports: ["8080"]
        methods: ["DELETE"]
```

* **`action: DENY`** refuses the calls that match a rule. It is checked before the `ALLOW` policies.
* **`methods`** and **`ports`** are what the rule looks at: a `DELETE` on port 8080, the port of the pod.

## Define What to Log

A [`Telemetry`](https://istio.io/latest/docs/reference/config/telemetry/) object changes the access log for one namespace:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: access-logs
spec:
  accessLogging:
  - providers:
    - name: envoy
    filter:
      expression: response.code >= 400
```

* **`providers`** says where the log goes. `envoy` is built in, and writes to the output of the proxy, where `kubectl logs` finds it.
* **`filter`** has a condition. Only calls that match it get a line: here the ones with an error.

Without the `filter`, this object turns the access log on for a namespace. Use that on a cluster where it is off.

> [!NOTE]
> Istio uses only one `Telemetry` for a whole namespace: the oldest. A second one has no effect, and `kubectl` doesn't warn you. So if your namespace already has one, for tracing for example, add the `accessLogging` part to that one.

## Define the Waypoint and Its Policy

The last two files are only for ambient mode. A [waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/) is the proxy that reads HTTP there:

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

It is a `Gateway` of the class `istio-waypoint`, for calls inside the mesh. **`HBONE`**, on port 15008, is the [encrypted tunnel](https://istio.io/latest/docs/ambient/architecture/hbone/) between ztunnel and the waypoint.

A policy for a waypoint is written differently:

```yaml
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata:
  name: httpbin-waypoint-allow
spec:
  targetRefs:
  - group: ""
    kind: Service
    name: httpbin
  action: ALLOW
  rules:
  - from:
    - source:
        serviceAccounts: ["shop"]
```

The rule is the same as in the first policy, but **`targetRefs`** comes in the place of the `selector`, and refers to the `Service`. With a `selector`, ztunnel checks the policy. With `targetRefs`, the waypoint does.

## How it works

### Sidecar mode

This diagram shows the refused call in sidecar mode. Both sidecars write a line, but only the second one knows the reason:

```mermaid
sequenceDiagram
    participant C as curl
    participant P1 as sidecar of curl
    participant P2 as sidecar of httpbin
    participant H as httpbin
    C->>P1: GET /status/200
    P1->>P2: encrypted (mutual TLS)
    Note over P2: checks the policies:<br/>curl isn't allowed
    P2-->>P1: 403 RBAC: access denied
    Note over P2: logs<br/>rbac_access_denied
    P1-->>C: 403 RBAC: access denied
    Note over P1: logs<br/>via_upstream
    Note over H: never gets the call
```

### Ambient mode

In ambient mode with a waypoint, the waypoint stands in the place of both sidecars, and refuses the call:

```mermaid
sequenceDiagram
    participant C as curl
    participant Z1 as ztunnel<br/>(node of curl)
    participant W as waypoint
    participant H as httpbin
    C->>Z1: GET /status/200
    Z1->>W: encrypted (mutual TLS)
    Note over W: checks the policies:<br/>curl isn't allowed
    W-->>Z1: 403 RBAC: access denied
    Note over W: logs<br/>rbac_access_denied
    Z1-->>C: 403 RBAC: access denied
    Note over Z1: logs a connection,<br/>without an error
    Note over H: never gets the call
```

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-access-logs
```

### Sidecar: without the mesh

Create a namespace for the first half of this example:

```bash
kubectl create namespace logs-sidecar
```

Deploy both applications in it. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl apply -n logs-sidecar -f httpbin.yaml -f curl.yaml
```

Wait until both run:

```bash
kubectl wait -n logs-sidecar --for=condition=Available deployment --all
```

It should print a line for each of them:

```text
deployment.apps/curl condition met
deployment.apps/httpbin condition met
```

Call `httpbin`. `-sS` hides the progress meter, but not the errors, and `-w` prints the status code below the answer:

```bash
kubectl exec -n logs-sidecar deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

The answer is empty, with the status code 200:

```text

200
```

There is no proxy between the two yet, so there is no access log.

### Sidecar: a call that works

Add the namespace to the mesh, with a label:

```bash
kubectl label namespace logs-sidecar istio-injection=enabled
```

The label only works for new pods, so restart the applications:

```bash
kubectl rollout restart -n logs-sidecar deployment
```

Wait until the new pods run:

```bash
kubectl rollout status -n logs-sidecar deployment
```

Then look at the pods:

```bash
kubectl get pod -n logs-sidecar
```

Both should now show `2/2`: the application and its sidecar. If you still see old pods, wait a few seconds and try again:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-6bb8d56d88-7mw8r      2/2     Running   0          25s
httpbin-65fb9d4f75-ftdh8   2/2     Running   0          25s
```

Make the same call. The pod now has two containers, and `-c curl` picks ours:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It still works:

```text

200
```

Now look at the log of the sidecar of `httpbin`. That is the container `istio-proxy`, and `--tail=1` shows the last line only:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

If the line isn't there yet, wait a second and try again. It is a long one:

```text
[2026-12-31T09:40:01.453Z] "GET /status/200 HTTP/1.1" 200 - via_upstream - "-" 0 0 0 0 "-" "curl/8.16.0" "84953767-d243-4831-a76d-2404712f3b85" "httpbin:8000" "10.244.2.7:8080" inbound|8080|| 127.0.0.6:49818 10.244.2.7:8080 10.244.2.6:35030 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

The [Istio documentation](https://istio.io/latest/docs/tasks/observability/logs/access-log/#default-access-log-format) has the full list of fields. These are the ones you need to find out why a call failed, from left to right:

| In the line | What it is |
| --- | --- |
| `"GET /status/200 HTTP/1.1"` | The request |
| `200` | The status code that the caller got |
| `-` | The response flags: a [short code](https://www.envoyproxy.io/docs/envoy/latest/configuration/advanced/substitution_formatter#config-access-log-format-response-flags) when the proxy itself had a problem, such as `UF` when it couldn't connect. `-` means that there was none |
| **`via_upstream`** | **The response code details: who gave this status code, and why.** `via_upstream` means that the proxy didn't, and only passed on an answer |
| `"curl/8.16.0"` and the ID after it | The client, and the ID of the request. That is the same in both sidecars, so you can find the two lines of one call |
| `"httpbin:8000"` and the address after it | The host that was called, and where the proxy sent the call to |

### Sidecar: a call that a policy refuses

Protect `httpbin` with the first policy:

```bash
kubectl apply -n logs-sidecar -f httpbin-allow-policy.yaml
```

**Wait a minute.** The sidecars keep the connection of our previous call open to use it again, and a call over that connection can still get through with the old rules.

Then make the call again:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

Now it should be refused:

```text
RBAC: access denied
403
```

This is all that the caller gets to know: no name of a policy, and no reason. Look at the log of the **caller** first:

```bash
kubectl logs -n logs-sidecar deploy/curl -c istio-proxy --tail=1
```

It has the 403, but as details only `via_upstream`:

```text
[2026-12-31T09:41:12.890Z] "GET /status/200 HTTP/1.1" 403 - via_upstream - "-" 0 19 4 4 "-" "curl/8.16.0" "61dfbc00-ab7a-4c99-94e3-7be07b38931b" "httpbin:8000" "10.244.2.7:8080" outbound|8000||httpbin.logs-sidecar.svc.cluster.local 10.244.2.6:53410 10.96.141.58:8000 10.244.2.6:50530 - default
```

So the sidecar of `curl` didn't refuse the call. It got this answer from the other side. Look there:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

This is the same call, with the same request ID, and now with the reason:

```text
[2026-12-31T09:41:12.893Z] "GET /status/200 HTTP/1.1" 403 - rbac_access_denied_matched_policy[none] - "-" 0 19 0 - "-" "curl/8.16.0" "61dfbc00-ab7a-4c99-94e3-7be07b38931b" "httpbin:8000" "-" inbound|8080|| - 10.244.2.7:8080 10.244.2.6:53410 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

**`rbac_access_denied_matched_policy[none]`** says that a policy refused the call, and that it matched `none`. That sounds like there is no policy, but it means the opposite: there is at least one `ALLOW` policy, and none of its rules match this call. Further on, there is `"-"` in the place of the address: the sidecar never sent the call to `httpbin`.

### Sidecar: who made the call?

Look for the rule that should have matched. For that you have to know who the caller is, and the access log doesn't say it. The sidecar can write down everything that it checks. This turns that on:

```bash
istioctl proxy-config log -n logs-sidecar deploy/httpbin --level rbac:debug
```

It prints a long list with the level of every part of the proxy. Make the call again:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

And read the last lines of the log:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=20
```

Before the line of the access log, there are now two messages about the policies. These are the parts that matter:

```text
… checking request: … uriSanPeerCertificate: spiffe://cluster.local/ns/logs-sidecar/sa/curl, …
… enforced denied, matched policy none
```

The caller is `sa/curl` in the namespace (`ns`) `logs-sidecar`: the service account `curl`. Our policy only has `shop`.

> [!WARNING]
> At this level, the sidecar also writes all headers of the request in its log, passwords and tokens included. Turn it off when you are done.

Put it back to its default:

```bash
istioctl proxy-config log -n logs-sidecar deploy/httpbin --level rbac:warning
```

Now repair the policy, by adding `curl` to the callers:

```bash
kubectl patch authorizationpolicy httpbin-allow -n logs-sidecar --type merge -p "spec: {rules: [{from: [{source: {serviceAccounts: [shop, curl]}}]}]}"
```

Wait a minute, and make the call:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It works again:

```text

200
```

### Sidecar: other calls that are refused

Not every refused call looks the same in the log. Add the policy that refuses a `DELETE`:

```bash
kubectl apply -n logs-sidecar -f httpbin-deny-policy.yaml
```

Wait a minute, and try one. `-X` chooses the method, and `/anything` accepts them all:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" -X DELETE http://httpbin:8000/anything
```

The caller sees exactly the same as before:

```text
RBAC: access denied
403
```

Look at the log of `httpbin`:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

This time, it names the policy:

```text
[2026-12-31T09:43:48.329Z] "DELETE /anything HTTP/1.1" 403 - rbac_access_denied_matched_policy[ns[logs-sidecar]-policy[httpbin-deny]-rule[0]] - "-" 0 19 0 - "-" "curl/8.16.0" "d695eb50-a2fe-4755-b523-9742af5238d2" "httpbin:8000" "-" inbound|8080|| - 10.244.2.7:8080 10.244.2.6:36066 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

`ns[logs-sidecar]-policy[httpbin-deny]-rule[0]` is the namespace, the name of the policy, and the rule in it that matched, counting from 0.

An application can also refuse a call by itself. `/status/403` does that:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/403
```

Again a 403, but without the text:

```text

403
```

Look at the log of `httpbin` once more:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

It says `via_upstream`, and there is an address where the call was sent to:

```text
[2026-12-31T09:43:54.599Z] "GET /status/403 HTTP/1.1" 403 - via_upstream - "-" 0 0 0 0 "-" "curl/8.16.0" "feaf7cd5-25d0-41b9-a451-64c2d227a53e" "httpbin:8000" "10.244.2.7:8080" inbound|8080|| 127.0.0.6:52672 10.244.2.7:8080 10.244.2.6:59308 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

So here no policy was involved, and you have to look in the application. In short, for a 403 in the log of the application that is **called**:

| Details | Who refused the call | Where to look |
| --- | --- | --- |
| `rbac_access_denied_matched_policy[none]` | The proxy: no `ALLOW` policy matches | The caller and the rules of all `ALLOW` policies |
| `rbac_access_denied_matched_policy[ns[…]-policy[…]-rule[…]]` | The proxy: this `DENY` policy matches | The rule it names |
| `via_upstream` | The application | The log of the application |

### Sidecar: log only the errors

One line per call in two sidecars is a lot, when there are many calls. Keep only the calls that go wrong:

```bash
kubectl apply -n logs-sidecar -f telemetry.yaml
```

Wait a minute, and make a call that fails:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/404
```

`httpbin` answers with a 404:

```text

404
```

Then one that works:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

This one gets a 200:

```text

200
```

Look at the last line of the log:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

It is the 404. The call after it isn't there:

```text
[2026-12-31T09:45:06.007Z] "GET /status/404 HTTP/1.1" 404 - via_upstream - "-" 0 0 0 0 "-" "curl/8.16.0" "9d19614a-5bb2-4af7-a58c-f98a5c188e9c" "httpbin:8000" "10.244.2.7:8080" inbound|8080|| 127.0.0.6:44472 10.244.2.7:8080 10.244.2.6:53122 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

A refused call is a 403, so it stays in the log. What you give up is the proof that a call did arrive, because the good ones are gone.

### Ambient: ztunnel refuses the call

For the second half, create another namespace, and add it to the mesh in ambient mode:

```bash
kubectl create namespace logs-ambient
```

The label is a different one than for sidecars:

```bash
kubectl label namespace logs-ambient istio.io/dataplane-mode=ambient
```

Deploy the same two applications:

```bash
kubectl apply -n logs-ambient -f httpbin.yaml -f curl.yaml
```

Wait until both run:

```bash
kubectl wait -n logs-ambient --for=condition=Available deployment --all
```

It should print a line for each of them:

```text
deployment.apps/curl condition met
deployment.apps/httpbin condition met
```

Protect `httpbin` with the first policy, the same file as before:

```bash
kubectl apply -n logs-ambient -f httpbin-allow-policy.yaml
```

Wait ten seconds, and make the call:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

There is no 403 this time. The connection was closed:

```text
curl: (56) Recv failure: Connection reset by peer

000
command terminated with exit code 56
```

The code `000` is how `curl` says that it got no answer at all. Nothing here says that a policy did this: it could also be a network problem. ztunnel knows more. There is one on every node, and `-l app=ztunnel` reads the log of all of them:

```bash
kubectl logs -n istio-system -l app=ztunnel --since=30s
```

There should be two lines with `error` for this call: one for the way out of `curl`, and one for the way into `httpbin`. This is the one for `httpbin`, without most of its fields:

```text
… error	access	connection complete	… src.identity="spiffe://cluster.local/ns/logs-ambient/sa/curl" … direction="inbound" … error="connection closed due to policy rejection: allow policies exist, but none allowed"
```

The reason is at the end: **`policy rejection: allow policies exist, but none allowed`**. It is what `none` means in the sidecar, in clearer words. And here you get the caller for free, in `src.identity`.

Add `curl` to the policy:

```bash
kubectl patch authorizationpolicy httpbin-allow -n logs-ambient --type merge -p "spec: {rules: [{from: [{source: {serviceAccounts: [shop, curl]}}]}]}"
```

Wait ten seconds, and make the call again:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It works:

```text

200
```

### Ambient: a 503 after adding a waypoint

To see requests in the log instead of connections, or to use rules on HTTP, you need a waypoint. Create it:

```bash
kubectl apply -n logs-ambient -f waypoint.yaml
```

Wait until it runs:

```bash
kubectl rollout status -n logs-ambient deployment/waypoint
```

The last line should say that it is rolled out:

```text
deployment "waypoint" successfully rolled out
```

Send the calls to `httpbin` through the waypoint, with a label on the `Service`:

```bash
kubectl label -n logs-ambient service httpbin istio.io/use-waypoint=waypoint
```

Wait ten seconds, and make the call that just worked:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

We didn't change the policy, and still it fails, with a 503 and not a 403:

```text
upstream connect error or disconnect/reset before headers. reset reason: connection termination
503
```

Look at the log of the waypoint:

```bash
kubectl logs -n logs-ambient deploy/waypoint --tail=1
```

It is the same kind of line as that of a sidecar:

```text
[2026-12-31T09:46:47.228Z] "GET /status/200 HTTP/1.1" 503 UC upstream_reset_before_response_started{connection_termination} - "-" 0 95 2 - "-" "curl/8.16.0" "f9aeb686-3f52-4822-95f2-d154d0992e34" "httpbin:8000" "envoy://connect_originate/10.244.2.8:8080" inbound-vip|8000|http|httpbin.logs-ambient.svc.cluster.local envoy://internal_client_address/ 10.96.115.161:8000 10.244.2.9:50952 - default
```

The flag `UC` stands for upstream connection termination: the other side closed the connection. That is all that the waypoint knows. The other side is the ztunnel of `httpbin`, so look there:

```bash
kubectl logs -n istio-system -l app=ztunnel --since=30s
```

One of the lines has an error. Again without most of its fields:

```text
… error	access	connection complete	… src.identity="spiffe://cluster.local/ns/logs-ambient/sa/waypoint" … direction="inbound" … error="connection closed due to policy rejection: allow policies exist, but none allowed"
```

**It is our policy again.** Look at `src.identity`: the caller isn't `curl` anymore, but `waypoint`. The call now has two parts, from `curl` to the waypoint and from the waypoint to `httpbin`, and ztunnel [only sees the second one](https://istio.io/latest/docs/ambient/usage/l4-policy/#considerations). A policy that looks at the caller has to move along to the waypoint.

### Ambient: the waypoint refuses the call

Remove the old policy:

```bash
kubectl delete authorizationpolicy -n logs-ambient httpbin-allow
```

And create the one for the waypoint. It has the mistake of the beginning in it again, so that we can compare the logs:

```bash
kubectl apply -n logs-ambient -f httpbin-waypoint-policy.yaml
```

Wait ten seconds, and make the call:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It is the answer that we know from the sidecar:

```text
RBAC: access denied
403
```

And so is the line in the log of the waypoint:

```bash
kubectl logs -n logs-ambient deploy/waypoint --tail=1
```

The details are the same as before, so the table above works here too:

```text
[2026-12-31T09:47:11.859Z] "GET /status/200 HTTP/1.1" 403 - rbac_access_denied_matched_policy[none] - "-" 0 19 0 - "-" "curl/8.16.0" "b75756d6-42e1-4107-bb35-5be16ce38ed4" "httpbin:8000" "-" inbound-vip|8000|http|httpbin.logs-ambient.svc.cluster.local - 10.96.115.161:8000 10.244.2.9:50952 - default
```

> [!NOTE]
> Calls that don't go through the waypoint aren't checked by this policy. In production, add a second policy that [only allows the waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/#require-waypoint) to call `httpbin`.

### Clean up

Delete the first namespace, with everything in it:

```bash
kubectl delete namespace logs-sidecar
```

Then the second one:

```bash
kubectl delete namespace logs-ambient
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to find out why a call is refused. The caller only sees `RBAC: access denied`, a closed connection, or even a 503. The reason is in the log of the proxy that refused the call: the sidecar of the application that is called, ztunnel, or the waypoint. The response code details say whether it was a policy, and which one, or the application itself.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
