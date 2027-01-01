# Istio Access Logs Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-access-logs/)._

This example shows how to use the access logs of [Istio](https://istio.io/). Istio sends the calls of your applications through proxies. In the access log, a proxy writes down which calls it got, and what it did with each of them: pass it on, or answer it itself. That helps you understand what happened to a call, and why.

The example starts with the default access log, and explains how to read a line. In that log, every call gets a line, but the line of a sidecar doesn't say which application made the call. So the example then changes two things: it logs only the calls that end with an error, and it adds the caller to each line. When the access log doesn't tell you enough, you can raise the log level of a proxy to get more details, and the example shows that too. It covers both [modes of Istio](https://istio.io/latest/docs/overview/dataplane-modes/), sidecar and ambient, because their logs are different.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`). The consumer makes three calls: one that works, one that gets an error from the provider, and one that a proxy of Istio blocks. We look each of them up in the access log. Then we change what gets logged, and ask one of the proxies for more details. We do this with sidecars first, and then in ambient mode.

## What You Need

* About 22 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [sidecar](../istio-sidecar-hello-world/README.md) or the [ambient](../istio-ambient-hello-world/README.md) hello world example.

## What Is an Access Log?

The calls in the mesh go through the proxies of Istio. A proxy does more than pass a call on: it encrypts the call, chooses where it goes, and checks if it is allowed. The applications don't see any of that, but you can follow it in the [access log](https://istio.io/latest/docs/tasks/observability/logs/access-log/). **For every call, a proxy can write a line that says what came in, what the proxy did with it, and how it ended.** You don't have to change your applications for it.

For an HTTP call, the default line tells you four things:

* **The call**: the method, the path, the host, and the client that made it.
* **The route**: the address that the proxy sent the call to.
* **The result**: the status code, how long it took, and how many bytes went back and forth.
* **The reason**: if the answer came from the application or from the proxy itself, and why.

Together, they tell you what happened to a call, also when everything went as it should: the call arrived, or a policy blocked a call that it has to block. And when the answer isn't the one you expect, the reason tells you where to look: in the configuration of Istio, or in the application.

You can change this log in two ways: choose which calls get a line, and choose which details are in it. This example does both.

### Which proxy writes it?

There are three kinds of proxies in this example:

* **Sidecar**: runs next to an application, in the same pod. This is the proxy of sidecar mode.
* **[ztunnel](https://istio.io/latest/docs/ambient/overview/#ztunnel)**: runs once on every node, and is shared by the pods there. This is the proxy of ambient mode.
* **[Waypoint](https://istio.io/latest/docs/ambient/overview/#waypoint-proxies)**: runs in a pod of its own, in ambient mode. You only add one where you need it.

The sidecar and the waypoint are **the same program**: [Envoy](https://www.envoyproxy.io/), an open source proxy that Istio uses in different places. So they write the same access log. **ztunnel is not an Envoy**, but a program of its own, made for ambient mode. It has an access log too, but it doesn't read HTTP. It only sees connections, so there is no path or status code in its log:

| | Sidecar and waypoint (Envoy) | ztunnel |
| --- | --- | --- |
| **One line for every** | HTTP request | Connection |
| **On by default** | No | Yes |
| **Says who called** | Only when you add it | Yes |
| **Choose which calls** | With a condition, in a [`Telemetry`](https://istio.io/latest/docs/reference/config/telemetry/) object | Only the errors, with a log level |
| **Choose the fields** | Yes, in the configuration of Istio | No |

### Access log or log level?

The access log is about the calls. In the same output, a proxy also writes messages about **its own work**: a certificate that it got, or a policy that it checked. Those messages have a level. When you choose one, you get the messages of that level and of the ones below it in this table:

| Level | What you get |
| --- | --- |
| `trace` | Every small step. Only for someone who knows the code of the proxy |
| `debug` | What the proxy checks and decides for each call |
| `info` | The normal events. The default of ztunnel |
| `warning` | Something that may be a problem. The default of Envoy |
| `error` | Something that went wrong |
| `critical` | The proxy can't go on. ztunnel doesn't have this one, and uses `error` |
| `off` | Nothing |

The access log of Envoy has no level: **it stays on, also at `off`**. The one of ztunnel does: a connection that works is `info`, and one that fails is `error`.

### A level for one component

You can set a level for the whole proxy, but at `debug`, a sidecar writes about 40 lines for a single call. So you usually set it for one part of the proxy, a **component**, and leave the others as they are. Envoy has more than 70 of them. These are useful with Istio:

| Component | What it shows at `debug` |
| --- | --- |
| `rbac` | How a call is compared with the rules of an `AuthorizationPolicy` |
| `router` | Which destination the proxy chose for a call |
| `connection` | The connections that open and close |

The command is [`istioctl proxy-config log`](https://istio.io/latest/docs/reference/commands/istioctl/#istioctl-proxy-config-log) for a sidecar or a waypoint, and [`istioctl ztunnel-config log`](https://istio.io/latest/docs/reference/commands/istioctl/#istioctl-ztunnel-config-log) for ztunnel. ztunnel has components of its own, such as `access` for its access log. The documentation of Envoy has more on [its log](https://www.envoyproxy.io/docs/envoy/latest/start/quick-start/run-envoy#envoy-logging), and the [full list of components](https://github.com/envoyproxy/envoy/blob/main/source/common/common/logger.h) is in its source code.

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
├── httpbin-deny-policy.yaml
├── httpbin.yaml
├── istio-access-logs.yaml
├── telemetry.yaml
├── waypoint.yaml
└── README.md
```

The applications are shorter versions of the [httpbin](https://github.com/istio/istio/tree/1.32.2/samples/httpbin) and [curl](https://github.com/istio/istio/tree/1.32.2/samples/curl) samples in the Istio repository.

We first go through the files, and deploy them in [Run it](#run-it). Most of them don't name a namespace: we choose that when we deploy them.

## Istio Setup

This example runs on the cluster of the [local setup example](../istio-local-setup/README.md), so follow that one first. Then check that Istio is running:

```bash
kubectl get pod -n istio-system
```

The output should look like this, with other letters and numbers at the end of the names:

```text
NAME                      READY   STATUS    RESTARTS   AGE
istio-cni-node-4vg22      1/1     Running   0          65s
istio-cni-node-89n55      1/1     Running   0          65s
istio-cni-node-q79x6      1/1     Running   0          65s
istiod-59cf577bbb-pzd9f   1/1     Running   0          64s
ztunnel-gj4lj             1/1     Running   0          10s
ztunnel-ssvzg             1/1     Running   0          10s
ztunnel-vzzfb             1/1     Running   0          10s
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

## Define a Policy That Blocks a Call

We also want to see a call that a proxy answers itself. For that we need a rule that it has to follow, in an [`AuthorizationPolicy`](https://istio.io/latest/docs/reference/config/security/authorization-policy/): an Istio object that says who may call an application. Ours refuses every call from `curl` to `httpbin`:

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
  - from:
    - source:
        serviceAccounts: ["curl"]
```

* **`selector`** picks the pods that the policy protects, by their labels.
* **`action: DENY`** refuses the calls that match a rule.
* **`serviceAccounts`** has the callers, by their service account.

It is only here to have something to look up in the log. You can do a lot more with these policies.

## Define the Details to Log

The default line doesn't say who made the call. To add that, we describe a line of our own. That is part of the configuration of Istio itself, so this file isn't for `kubectl` but for `istioctl install`:

```yaml
apiVersion: install.istio.io/v1alpha1
kind: IstioOperator
spec:
  profile: ambient
  meshConfig:
    accessLogFile: /dev/stdout
    extensionProviders:
    - name: detailed-log
      envoyFileAccessLog:
        path: /dev/stdout
        logFormat:
          labels:
            time: "%START_TIME%"
            method: "%REQ(:METHOD)%"
            path: "%REQ(:PATH)%"
            status: "%RESPONSE_CODE%"
            details: "%RESPONSE_CODE_DETAILS%"
            caller: "%DOWNSTREAM_PEER_URI_SAN%"
            duration_ms: "%DURATION%"
            request_id: "%REQ(X-REQUEST-ID)%"
```

* **`profile`** and **`accessLogFile`** are the options of the local setup. We repeat them, because an option that isn't in the file goes back to its default. Don't let the name `ambient` confuse you: this profile installs what both modes need, sidecar mode too.
* **`extensionProviders`** is a list of places that Istio can send data to. Ours gets the name `detailed-log`.
* **[`envoyFileAccessLog`](https://istio.io/latest/docs/reference/config/istio.mesh.v1alpha1/#MeshConfig-ExtensionProvider-EnvoyFileAccessLogProvider)** writes an access log to a file. `/dev/stdout` is the output of the proxy, where `kubectl logs` finds it.
* **`labels`** has the fields, with a name that we choose. It makes every line a JSON object, which is easier to read and to search than the default line.
* The values between `%` are [variables of Envoy](https://www.envoyproxy.io/docs/envoy/latest/configuration/advanced/substitution_formatter). **`%DOWNSTREAM_PEER_URI_SAN%`** is the one we do this for: the identity in the certificate of the caller.

This only makes the line known. No proxy uses it yet.

## Define Which Calls to Log

A [`Telemetry`](https://istio.io/latest/docs/reference/config/telemetry/) object changes the access log for one namespace:

```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata:
  name: access-logs
spec:
  accessLogging:
  - providers:
    - name: detailed-log
    filter:
      expression: response.code >= 400
```

* **`providers`** says which log to write: our own. For the default line, use the name `envoy`, which is built in.
* **`filter`** has a condition. Only calls that match it get a line: here the ones with an error.

Without the `filter`, every call gets a line. Use that with `envoy` to turn the access log on, on a cluster where it is off.

> [!NOTE]
> Istio uses only one `Telemetry` for a whole namespace: the oldest. A second one has no effect, and `kubectl` doesn't warn you. So if your namespace already has one, for tracing for example, add the `accessLogging` part to that one.

## Define the Waypoint

The last file is only for ambient mode. A [waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/) is the proxy that reads HTTP there:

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

## How it works

### Sidecar mode

This diagram shows the call that Istio blocks. Both sidecars write a line, but only the second one knows the reason:

```mermaid
sequenceDiagram
    participant C as curl
    participant P1 as sidecar of curl
    participant P2 as sidecar of httpbin
    participant H as httpbin
    C->>P1: GET /status/200
    P1->>P2: encrypted (mutual TLS)
    Note over P2: checks the policy:<br/>curl isn't allowed
    P2-->>P1: 403
    Note over P2: logs the 403<br/>and the policy
    P1-->>C: 403
    Note over P1: logs the 403
    Note over H: never gets the call
```

### Ambient mode

This is a call that works, in ambient mode with a waypoint. Each proxy logs what it sees:

```mermaid
sequenceDiagram
    participant C as curl
    participant Z as ztunnel<br/>(node of curl)
    participant W as waypoint
    participant H as httpbin
    C->>Z: GET /status/200
    Z->>W: encrypted (mutual TLS)
    W->>H: through the ztunnel of httpbin
    H-->>W: 200
    Note over W: logs the request:<br/>path and status code
    W-->>Z: 200
    Z-->>C: 200
    Note over Z: logs the connection:<br/>caller and bytes
```

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-access-logs
```

### Sidecar: deploy the applications

Create a namespace for the first half of this example:

```bash
kubectl create namespace logs-sidecar
```

Add it to the mesh with a label, so that every pod in it gets a sidecar. The `-n` option in the commands after this one is short for `--namespace`:

```bash
kubectl label namespace logs-sidecar istio-injection=enabled
```

Deploy both applications in it:

```bash
kubectl apply -n logs-sidecar -f httpbin.yaml -f curl.yaml
```

Wait until both run:

```bash
kubectl wait -n logs-sidecar --for=condition=Available deployment --all
```

Then look at the pods:

```bash
kubectl get pod -n logs-sidecar
```

Both should show `2/2`: the application and its sidecar:

```text
NAME                       READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-t5tbj       2/2     Running   0          10s
httpbin-66858df76d-crht7   2/2     Running   0          10s
```

### Sidecar: a call that works

Call `httpbin`. The pod has two containers, and `-c curl` picks ours. `-sS` hides the progress meter, but not the errors, and `-w` prints the status code below the answer:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

The answer is empty, with the status code 200:

```text

200
```

Now look at the log of the sidecar of `httpbin`. That is the container `istio-proxy`, and `--tail=1` shows the last line only:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

If the line isn't there yet, wait a second and try again. It is a long one:

```text
[2027-01-01T13:42:52.655Z] "GET /status/200 HTTP/1.1" 200 - via_upstream - "-" 0 0 0 0 "-" "curl/8.16.0" "d016be7c-1d7a-4564-a664-ead11db7d5e9" "httpbin:8000" "10.244.1.15:8080" inbound|8080|| 127.0.0.6:38544 10.244.1.15:8080 10.244.1.16:44006 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

The [Istio documentation](https://istio.io/latest/docs/tasks/observability/logs/access-log/#default-access-log-format) has the full list of fields. These are the ones that tell you what happened to the call, from left to right:

| In the line | What it is |
| --- | --- |
| `"GET /status/200 HTTP/1.1"` | The request |
| `200` | The status code that the caller got |
| `-` | The response flags: a [short code](https://www.envoyproxy.io/docs/envoy/latest/configuration/advanced/substitution_formatter#config-access-log-format-response-flags) when the proxy itself had a problem, such as `UF` when it couldn't connect. `-` means that there was none |
| **`via_upstream`** | **The response code details: who gave this status code, and why.** `via_upstream` means that the proxy didn't, and only passed on an answer |
| `"curl/8.16.0"` and the ID after it | The client, and the ID of the request. That is the same in both sidecars, so you can find the two lines of one call |
| `"httpbin:8000"` and the address after it | The host that was called, and where the proxy sent the call to |

### Sidecar: an error from the application

Now make a call that goes wrong. `/status/403` makes `httpbin` answer with a 403, the status code for a call that isn't allowed:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/403
```

There is the 403:

```text

403
```

Look at the log of `httpbin`:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

The status code is another one, but the details still say `via_upstream`:

```text
[2027-01-01T13:43:02.966Z] "GET /status/403 HTTP/1.1" 403 - via_upstream - "-" 0 0 0 0 "-" "curl/8.16.0" "83f0ef1b-4752-4b51-a735-cdb6cd72badb" "httpbin:8000" "10.244.1.15:8080" inbound|8080|| 127.0.0.6:59928 10.244.1.15:8080 10.244.1.16:47140 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

So the proxy passed the call on, and the 403 is from the application. That is where you have to look for the reason.

### Sidecar: a call that the proxy blocks

Now we let Istio refuse the calls from `curl`. We do this by deploying the `AuthorizationPolicy` that we [defined earlier](#define-a-policy-that-blocks-a-call). It has the action `DENY`, and `curl` as the caller. Istio passes it on to the sidecar of `httpbin`, which then checks every call that comes in, and refuses the ones from `curl`:

```bash
kubectl apply -n logs-sidecar -f httpbin-deny-policy.yaml
```

**Wait a minute.** The sidecars keep the connection of our previous call open to use it again, and a call over that connection can still get through with the old rules.

Then make the call that worked:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It is a 403 again. This time there is a text too, from Istio:

```text
RBAC: access denied
403
```

Look at the log of `httpbin`:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

Here the details are different:

```text
[2027-01-01T13:44:13.404Z] "GET /status/200 HTTP/1.1" 403 - rbac_access_denied_matched_policy[ns[logs-sidecar]-policy[httpbin-deny]-rule[0]] - "-" 0 19 0 - "-" "curl/8.16.0" "ff06d064-478a-4be2-a822-7aaddef0cbf7" "httpbin:8000" "-" inbound|8080|| - 10.244.1.15:8080 10.244.1.16:49320 outbound_.8000_._.httpbin.logs-sidecar.svc.cluster.local default
```

**`rbac_access_denied_matched_policy[…]`** says that the proxy refused the call itself, because of a policy. Between the brackets is the one that did it: `httpbin-deny` in the namespace (`ns`) `logs-sidecar`. RBAC stands for role-based access control, and is the name of the [part of Envoy](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/rbac_filter) that checks the policies. Further on, there is `"-"` in the place of the address: the call never went to `httpbin`.

The sidecar of `curl` has a line for this call too:

```bash
kubectl logs -n logs-sidecar deploy/curl -c istio-proxy --tail=1
```

It is the same request ID, but without the reason:

```text
[2027-01-01T13:44:13.401Z] "GET /status/200 HTTP/1.1" 403 - via_upstream - "-" 0 19 2 2 "-" "curl/8.16.0" "ff06d064-478a-4be2-a822-7aaddef0cbf7" "httpbin:8000" "10.244.1.15:8080" outbound|8000||httpbin.logs-sidecar.svc.cluster.local 10.244.1.16:49320 10.96.10.163:8000 10.244.1.16:37776 - default
```

For this sidecar, the answer came from the other side, so it says `via_upstream`. **For the reason, look in the log of the application that is called.**

### Sidecar: log only the errors, and the caller

The default line has no field for who made the call. Our own line does. First tell Istio about it. This is the same command as in the local setup, but with our file:

```bash
istioctl install -f istio-access-logs.yaml -y
```

> [!WARNING]
> This command sets the whole configuration of Istio: everything that isn't in our file goes back to its default. Did you change that configuration before, for example in another tutorial? Then add those changes to `istio-access-logs.yaml` first, or they are gone. The `istioctl install` in [Clean up](#clean-up) also removes them, because it goes back to the local setup.

It only changes the configuration of Istio, so its pods don't restart. Then use the line in our namespace, for the calls with an error:

```bash
kubectl apply -n logs-sidecar -f telemetry.yaml
```

Wait a minute, and make the blocked call again:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

Nothing changes for the caller:

```text
RBAC: access denied
403
```

Look at the log of `httpbin`:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

The line now has our fields, in alphabetical order:

```text
{"caller":"spiffe://cluster.local/ns/logs-sidecar/sa/curl","details":"rbac_access_denied_matched_policy[ns[logs-sidecar]-policy[httpbin-deny]-rule[0]]","duration_ms":0,"method":"GET","path":"/status/200","request_id":"60d1c337-6406-40b5-9303-1394384ec26b","status":403,"time":"2027-01-01T13:45:35.970Z"}
```

**`caller`** is the [identity](https://istio.io/latest/docs/concepts/security/#istio-identity) of the application that made the call: `sa/curl` is the service account `curl`, in the namespace (`ns`) `logs-sidecar`.

To see what the `filter` does, we need a call that works. Remove the policy:

```bash
kubectl delete -n logs-sidecar -f httpbin-deny-policy.yaml
```

Wait a minute, and make the call:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It works again:

```text

200
```

Look at the last line of the log once more:

```bash
kubectl logs -n logs-sidecar deploy/httpbin -c istio-proxy --tail=1
```

It is still the blocked call, with the same `request_id`. The call that works isn't there:

```text
{"caller":"spiffe://cluster.local/ns/logs-sidecar/sa/curl","details":"rbac_access_denied_matched_policy[ns[logs-sidecar]-policy[httpbin-deny]-rule[0]]","duration_ms":0,"method":"GET","path":"/status/200","request_id":"60d1c337-6406-40b5-9303-1394384ec26b","status":403,"time":"2027-01-01T13:45:35.970Z"}
```

That saves a lot of lines when there are many calls. What you give up is the proof that a call did arrive, because the good ones are gone.

### Sidecar: a log level for one component

Sometimes the access log isn't enough, and you want to know what the proxy does with a call. Look at the log levels of the sidecar of `curl`:

```bash
istioctl proxy-config log -n logs-sidecar deploy/curl
```

It is a long list, with a level for every component. This is the beginning of it:

```text
curl-c54f9f4cf-t5tbj.logs-sidecar:
active loggers:
  a2a: warning
  admin: warning
  ai_protocol_manager: warning
  …
```

Set only `router` to `debug`, the component that sends a call to its destination:

```bash
istioctl proxy-config log -n logs-sidecar deploy/curl --level router:debug
```

It prints the list again, now with `router: debug`. Make a call:

```bash
kubectl exec -n logs-sidecar deploy/curl -c curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It works as before:

```text

200
```

And read the last lines of the log:

```bash
kubectl logs -n logs-sidecar deploy/curl -c istio-proxy --tail=40
```

There are many lines now, also for the health checks of Kubernetes. This is the one that matters, without its beginning:

```text
… cluster 'outbound|8000||httpbin.logs-sidecar.svc.cluster.local' match for URL '/status/200' …
```

A `cluster` is the name that Envoy has for a destination. So this is where the proxy sent our call: to port 8000 of the `Service` `httpbin`. The access log stays as it was, and has no line for this call, because of our `filter`.

> [!WARNING]
> At this level, the sidecar also writes all headers of the request in its log, passwords and tokens included. Turn it off when you are done.

We changed the level in the sidecar of `curl`, so that is where we undo it. This command sets every component of that sidecar back to `warning`, the default. The `-r` at the end is short for `--reset`:

```bash
istioctl proxy-config log -n logs-sidecar deploy/curl -r
```

### Ambient: a connection in the log of ztunnel

For the second half, create another namespace:

```bash
kubectl create namespace logs-ambient
```

Add it to the mesh in ambient mode. The label is a different one than for sidecars:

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

Wait ten seconds, and make a call. There is no sidecar, so we don't need `-c curl`:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It works:

```text

200
```

There is a ztunnel on every node, and `-l app=ztunnel` reads the log of all of them:

```bash
kubectl logs -n istio-system -l app=ztunnel --since=30s
```

There should be two lines with `access` for this call: one for the way out of `curl` (`outbound`), and one for the way into `httpbin` (`inbound`). This is the second one, without some of its fields:

```text
… info	access	connection complete	… src.identity="spiffe://cluster.local/ns/logs-ambient/sa/curl" … dst.service="httpbin.logs-ambient.svc.cluster.local" … direction="inbound" bytes_sent=188 bytes_recv=86 duration="1ms"
```

It is a line about a **connection**: who made it (`src.identity`), where it went (`dst.service`), how many bytes went over it, and how long it took. There is no path and no status code, because ztunnel doesn't read HTTP. But you get the caller without any setup.

### Ambient: a call that ztunnel blocks

Use the same policy as before:

```bash
kubectl apply -n logs-ambient -f httpbin-deny-policy.yaml
```

Wait ten seconds, and make the call:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

There is no 403 this time. ztunnel doesn't read HTTP, so it can't send one. It closes the connection:

```text

curl: (56) Recv failure: Connection reset by peer
000
command terminated with exit code 56
```

The code `000` is how `curl` says that it got no answer at all. Nothing here says that a policy did this: it could also be a network problem. The log of ztunnel knows more:

```bash
kubectl logs -n istio-system -l app=ztunnel --since=30s
```

The two lines for this call now have the level `error`. This is the `inbound` one, again without some of its fields:

```text
… error	access	connection complete	… src.identity="spiffe://cluster.local/ns/logs-ambient/sa/curl" … dst.service="httpbin.logs-ambient.svc.cluster.local" … direction="inbound" … error="connection closed due to policy rejection: explicitly denied by: logs-ambient/httpbin-deny"
```

At the end is the reason: **`explicitly denied by`**, and the name of our policy.

Remove the policy:

```bash
kubectl delete -n logs-ambient -f httpbin-deny-policy.yaml
```

### Ambient: log only the errors

ztunnel doesn't look at a `Telemetry`. Its access log follows the log level: `info` for a connection that works, and `error` for one that fails. So to keep only the errors, set the component `access` to `error`. The `info` after it is for all the others. Mind the `=`, where the sidecar has a `:`:

```bash
istioctl ztunnel-config log --level access=error,info
```

It changes every ztunnel, so this is for **the whole mesh** and not for one namespace:

```text
ztunnel-gj4lj.istio-system:
current log level is hickory_server::server=off,access=error,info

ztunnel-ssvzg.istio-system:
current log level is hickory_server::server=off,access=error,info

ztunnel-vzzfb.istio-system:
current log level is hickory_server::server=off,access=error,info
```

Wait ten seconds, and make the call that works:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

It still gets its 200:

```text

200
```

Right after it, look at the log of the last ten seconds:

```bash
kubectl logs -n istio-system -l app=ztunnel --since=10s
```

There is no line with `access` for this call. Now undo the change. This command sets every ztunnel back to `info`, the default, again with `-r`:

```bash
istioctl ztunnel-config log -r
```

### Ambient: a request in the log of a waypoint

To see the requests too, you need a waypoint. Create it:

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

Wait ten seconds, and make the call:

```bash
kubectl exec -n logs-ambient deploy/curl -- curl -sS -w "\n%{http_code}\n" http://httpbin:8000/status/200
```

Nothing changes for the caller:

```text

200
```

Look at the log of the waypoint:

```bash
kubectl logs -n logs-ambient deploy/waypoint --tail=1
```

It is the same kind of line as that of a sidecar, because both are an Envoy:

```text
[2027-01-01T13:51:35.350Z] "GET /status/200 HTTP/1.1" 200 - via_upstream - "-" 0 0 3 2 "-" "curl/8.16.0" "a70dfc0f-55a8-4c54-8992-d00c6efcf86b" "httpbin:8000" "envoy://connect_originate/10.244.1.17:8080" inbound-vip|8000|http|httpbin.logs-ambient.svc.cluster.local envoy://internal_client_address/ 10.96.197.163:8000 10.244.1.18:46272 - default
```

So you can read it, and tune it, in the same way: a waypoint uses the `Telemetry` of its namespace too. Only the `caller` of our own line stays empty there, because a waypoint keeps it in another place. Use `%FILTER_STATE(io.istio.peer_principal)%` for that field instead.

### Clean up

Delete the first namespace, with everything in it:

```bash
kubectl delete namespace logs-sidecar
```

Then the second one:

```bash
kubectl delete namespace logs-ambient
```

Istio still has our line in its configuration. This is the command of the local setup, which takes it out:

```bash
istioctl install --set profile=ambient --set meshConfig.accessLogFile=/dev/stdout -y
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how to read the access logs of Istio, and how to tune them. The sidecar and the waypoint write a line for every request, and the response code details in it say if the proxy or the application gave the answer, and why. With a `Telemetry` you choose which calls get a line, and with a provider of your own which details. ztunnel writes a line for every connection, with the caller in it, and only its log level changes that. When you need to know more, set the log level of one component of the proxy.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
