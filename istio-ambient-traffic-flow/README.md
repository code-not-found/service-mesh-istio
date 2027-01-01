# Istio Ambient Traffic Flow Example

_This tutorial is also on [codenotfound.com](https://codenotfound.com/blog/istio-ambient-traffic-flow/)._

This example follows one call between two applications in an [Istio](https://istio.io/) service mesh, step by step, in [ambient mode](https://istio.io/latest/docs/overview/dataplane-modes/). The applications have no proxy next to them. Instead, the call goes through ztunnel, a proxy that runs on every node: once where the call leaves, and once where it arrives. We look at the network rules that catch the call, and then use `istioctl` to read what ztunnel does with it. Then we add a second proxy in between, the waypoint, and read what that one does.

## What You Will Build

Two applications on the cluster of the [local setup example](../istio-local-setup/README.md): a consumer (`curl`) and a provider (`httpbin`), both in the mesh in ambient mode. We print the network rules inside the `curl` pod, and then ask ztunnel where a call goes, one step at a time. Then we go to the other side, where the call arrives, and see how ztunnel hands it to the application. After that, we put a [waypoint](https://istio.io/latest/docs/ambient/usage/waypoint/) in front of `httpbin`, with an [`HTTPRoute`](https://gateway-api.sigs.k8s.io/reference/api-types/httproute/): an object with rules that say where a call goes, and what changes on the way. At the end we break the call on purpose, and use the same commands to find the step where it stops.

## What You Need

* About 23 minutes to read
* A favourite text editor or IDE
* The cluster with Istio from the [local setup example](../istio-local-setup/README.md), running

> [!TIP]
> Looking for more Istio tutorials? See the [overview](../README.md). If you haven't added an application to the mesh before, start with the [ambient hello world example](../istio-ambient-hello-world/README.md).

## How Does Ambient Mode Handle Traffic?

In ambient mode, Istio leaves the pods as they are. It runs one proxy on every node, [ztunnel](https://istio.io/latest/docs/ambient/architecture/data-plane/), which all pods on that node share. All calls in and out of the application should go through it, so something has to **catch the call and hand it to ztunnel**. That is traffic interception.

Istio does it with the network rules of Linux, called [iptables](https://man7.org/linux/man-pages/man8/iptables.8.html). Every pod has a network of its own, with its own rules. Istio adds rules there that change the destination of a call: what goes out is sent to port 15001 of the pod. ztunnel [listens on that port](https://istio.io/latest/docs/ambient/architecture/traffic-redirection/), inside the network of the pod, although it runs outside it.

From there on, ztunnel decides. It finds out which `Service` the call was going to, picks a pod, and sends the call there through an encrypted tunnel, on port 15008. ztunnel doesn't read the HTTP in the call. If you need that, for example to choose a route by the path, you add a **waypoint**: an [Envoy](https://www.envoyproxy.io/) in a pod of its own. ztunnel then sends the call to the waypoint first:

```mermaid
flowchart TB
    subgraph consumer["curl pod"]
        curl["curl"] --> rules1["network rules<br/>(catch the call)"]
    end
    subgraph ztunnel1["ztunnel, on the node of curl"]
        service1["service<br/>(where the call was going)"] -->|without a waypoint| workload1["workload<br/>(which pod)"]
    end
    subgraph waypoint["waypoint (Envoy)"]
        route1["route<br/>(which rule matches)"] --> cluster1["cluster<br/>(which service)"]
        cluster1 --> endpoint1["endpoint<br/>(which pod)"]
    end
    subgraph ztunnel2["ztunnel, on the node of httpbin"]
        tunnel2["port 15008<br/>(where the tunnel ends)"]
    end
    subgraph provider["httpbin pod"]
        httpbin["httpbin"]
    end
    rules1 --> service1
    service1 -->|with a waypoint| route1
    workload1 --> tunnel2
    endpoint1 --> tunnel2
    tunnel2 --> httpbin
```

| Step | What it is | Where |
| --- | --- | --- |
| 1. **Service** | A Kubernetes `Service`: its address, its pods, and its waypoint if it has one | ztunnel |
| 2. **Workload** | One pod: its address, its node, and whether it accepts the encrypted tunnel | ztunnel |
| 3. **Route** | A rule that looks at the path of a call, and picks a cluster | waypoint |
| 4. **Cluster** | A group of addresses that do the same work: usually a Kubernetes `Service` | waypoint |
| 5. **Endpoint** | One address in that group: usually a pod | waypoint |

A cluster in Envoy has nothing to do with the Kubernetes cluster.

`istiod`, the control plane of Istio, sends both proxies their configuration, and keeps it up to date when something changes in the mesh. Istio has a command to show each of the steps: `istioctl ztunnel-config` for ztunnel, and `istioctl proxy-config` for the waypoint. Together they answer the question "where does my call go?".

## General Project Overview

Tools used:

* Istio 1.32
* Kubernetes 1.36
* Gateway API 1.7
* kind 0.33

The example has one file per application, one for the waypoint and one for the route:

```text
istio-ambient-traffic-flow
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

All pods should be `Running`. We need all three parts here: `istio-cni-node` writes the network rules in a pod, `ztunnel` handles the calls, and `istiod` sends the proxies their configuration.

The local setup also installed the [Gateway API](https://gateway-api.sigs.k8s.io/), which we need for the waypoint and the route. And it turned on the [access log](https://istio.io/latest/docs/tasks/observability/logs/access-log/), so the waypoint logs the calls it handles. We use that at the end.

## Define the Provider

The provider is [go-httpbin](https://github.com/mccutchen/go-httpbin), a small web server made for testing HTTP clients. We use its [`/hostname`](https://httpbingo.org/#ENDPOINTS) endpoint, which answers with the name of the machine it runs on. In Kubernetes, that is the name of the pod.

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
    port: 80
    targetPort: 8080
  selector:
    app: httpbin
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: httpbin
spec:
  replicas: 2
  selector:
    matchLabels:
      app: httpbin
  template:
    metadata:
      labels:
        app: httpbin
    spec:
      serviceAccountName: httpbin
      containers:
      - name: httpbin
        image: docker.io/mccutchen/go-httpbin:v2.15.0
        env:
        - name: USE_REAL_HOSTNAME
          value: "true"
        ports:
        - containerPort: 8080
```

This is plain Kubernetes: nothing in the file mentions Istio. Three things to notice, as they come back later:

* **`port: 80`** is the port of the `Service`, the one that the consumer calls. **`targetPort: 8080`** is the port of the pod, where the application listens.
* **`replicas: 2`** starts two pods, so there is something to choose from.
* **`USE_REAL_HOSTNAME`** makes `/hostname` answer with the real name. By default, go-httpbin hides it.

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

It has no `Service`, because nobody calls it.

## Define the Waypoint

The last two files are for the mesh. The first one is the waypoint: a `Gateway`, one of the types of the Gateway API:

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
* **`HBONE`**, on port 15008, is the [encrypted tunnel](https://istio.io/latest/docs/ambient/architecture/hbone/) of ambient mode. The waypoint gets its calls through it, just like the pods.

## Define the Route

The route is an `HTTPRoute`, also from the Gateway API. We want to call `/hello`, a path that `httpbin` doesn't have. So the first rule changes it to `/hostname`:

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
    port: 80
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
          replaceFullPath: /hostname
    backendRefs:
    - name: httpbin
      port: 80
  - backendRefs:
    - name: httpbin
      port: 80
```

* **`parentRefs`** says which calls the rules are for: the ones to our `Service`, `httpbin`, on port 80.
* **The first rule** matches the path `/hello`, and rewrites it.
* **The second rule** has no `matches`, so it takes everything else.

The order of the rules doesn't matter here. In an `HTTPRoute`, [the most specific match goes first](https://gateway-api.sigs.k8s.io/reference/api-spec/main/spec/#httprouterule), and an exact path is more specific than no path at all.

## How it works

This diagram shows the call to `/hello` in [Run it](#run-it), with everything in place: both pods are in the mesh, and the waypoint and the route are there. The numbers are ports, except for the mark.

```mermaid
sequenceDiagram
    box curl pod
        participant C as curl
        participant R1 as network rules
    end
    participant Z1 as ztunnel<br/>(node of curl)
    participant W as waypoint
    participant Z2 as ztunnel<br/>(node of httpbin)
    box httpbin pod
        participant R2 as network rules
        participant H as httpbin
    end
    C->>R1: GET /hello, to the Service, port 80
    R1->>Z1: sent to 15001 instead
    Note over Z1: service: httpbin,<br/>which has a waypoint
    Z1->>R1: to the waypoint, port 15008
    Note over R1: comes from ztunnel<br/>(mark 0x539): let it through
    R1->>W: encrypted (mutual TLS)
    Note over W: route: /hello becomes /hostname<br/>cluster: httpbin<br/>endpoint: one of the two pods
    W->>Z2: encrypted (mutual TLS), to that pod, port 15008
    Z2->>R2: GET /hostname, to httpbin, port 8080
    Note over R2: stays inside the pod:<br/>let it through
    R2->>H: GET /hostname, port 8080
    H-->>C: 200, back the same way
```

ztunnel makes its own calls from the network of the pod, so they pass the same network rules. If the rules caught them too, they would go round in circles. So the rules let them through:

* **On the side of `curl`**, ztunnel calls the waypoint, or another pod. It puts a mark on that call, the number `0x539`, and the rules only catch calls without it.
* **On the side of `httpbin`**, ztunnel calls the application inside the pod. The rules leave calls that stay inside the pod alone.

If both pods run on the same node, it is twice the same ztunnel. The call is still encrypted.

## Run it

Run the commands in the folder of this example. If you are still in the folder of another example, go there with:

```bash
cd ../istio-ambient-traffic-flow
```

### Without the mesh

Create a namespace for this example. It keeps our applications apart from everything else on the cluster:

```bash
kubectl create namespace traffic-flow
```

If it already exists, you still have the sidecar example running: [clean that up](../istio-sidecar-traffic-flow/README.md#clean-up) first.

Deploy both applications in it. The `-n` option is short for `--namespace`, and says which namespace a command is for:

```bash
kubectl apply -n traffic-flow -f httpbin.yaml -f curl.yaml
```

Then look at the pods. If they aren't `Running` yet, wait a few seconds and try again:

```bash
kubectl get pod -n traffic-flow
```

You should see three pods, with one container each:

```text
NAME                      READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-trh67      1/1     Running   0          6s
httpbin-6d957cd7f-7f946   1/1     Running   0          6s
httpbin-6d957cd7f-vzqnl   1/1     Running   0          6s
```

Make the first call, from the consumer to the provider. With `kubectl exec` we run a command inside a pod: here, the `curl` command in the `curl` pod. The `-c` option names the container, because we add a few temporary ones to this pod later. And `-s` hides the progress meter:

```bash
kubectl exec -n traffic-flow deploy/curl -c curl -- curl -s http://httpbin/hostname
```

One of the two `httpbin` pods should answer with its name:

```text
{
  "hostname": "httpbin-6d957cd7f-7f946"
}
```

We called the `Service`, and [Kubernetes picked the pod](https://kubernetes.io/docs/reference/networking/virtual-ips/). With the mesh, ztunnel does that instead.

For that, the call first has to get to ztunnel, with the network rules in the pod itself. We didn't add the pod to the mesh yet, so they shouldn't be there. Our `curl` image doesn't have the tool to check that, so we add a [temporary container](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/#ephemeral-container) to the running pod with `kubectl debug`. It shares the network of the pod, so it sees the same rules:

```bash
kubectl debug -n traffic-flow $(kubectl get pod -n traffic-flow -l app=curl -o name) --image=docker.io/istio/proxyv2:1.32.2 --profile=netadmin -c rules-before -- iptables-save -t nat
```

* **The part in `$( )`** looks up the name of the pod, because `kubectl debug` can't find it through the `Deployment`.
* **`--image`** is Istio's own proxy image, only because it has `iptables` in it.
* **`--profile=netadmin`** gives the container permission to read the network rules.
* **`-c rules-before`** is the name of the temporary container.
* **`iptables-save -t nat`** prints the rules that can change the destination of a call.

This starts the container, and shows nothing yet. What it printed is in its log:

```bash
kubectl logs -n traffic-flow deploy/curl -c rules-before
```

If it says that the container is "waiting to start", the image is still downloading, which can take a minute the first time. Try again after that. There should be no rules at all, only four empty lists:

```text
# Generated by iptables-save v1.8.10 (nf_tables) on Wed Dec 30 07:30:12 2026
*nat
:PREROUTING ACCEPT [0:0]
:INPUT ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
:POSTROUTING ACCEPT [0:0]
COMMIT
# Completed on Wed Dec 30 07:30:12 2026
```

### With the mesh

A label on the namespace adds its pods to the mesh:

```bash
kubectl label namespace traffic-flow istio.io/dataplane-mode=ambient
```

We don't have to restart the applications: `istio-cni-node` sees the label, and adds the running pods. Look at the pods again:

```bash
kubectl get pod -n traffic-flow
```

They should be the same pods as before, still with one container each:

```text
NAME                      READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-trh67      1/1     Running   0          37s
httpbin-6d957cd7f-7f946   1/1     Running   0          37s
httpbin-6d957cd7f-vzqnl   1/1     Running   0          37s
```

Make the same call again:

```bash
kubectl exec -n traffic-flow deploy/curl -c curl -- curl -s http://httpbin/hostname
```

It should still work:

```text
{
  "hostname": "httpbin-6d957cd7f-vzqnl"
}
```

### The rules that catch the call

Print the network rules once more. The pod is still the same one, so this temporary container needs another name:

```bash
kubectl debug -n traffic-flow $(kubectl get pod -n traffic-flow -l app=curl -o name) --image=docker.io/istio/proxyv2:1.32.2 --profile=netadmin -c rules-after -- iptables-save -t nat
```

Then read its log:

```bash
kubectl logs -n traffic-flow deploy/curl -c rules-after
```

This time there should be more of them. These are the ones that matter here:

```text
-A PREROUTING -j ISTIO_PRERT
-A OUTPUT -j ISTIO_OUTPUT
-A ISTIO_OUTPUT ! -d 127.0.0.1/32 -o lo -j ACCEPT
-A ISTIO_OUTPUT ! -d 127.0.0.1/32 -p tcp -m mark ! --mark 0x539/0xfff -j REDIRECT --to-ports 15001
-A ISTIO_PRERT ! -d 127.0.0.1/32 -p tcp -m tcp ! --dport 15008 -m mark ! --mark 0x539/0xfff -j REDIRECT --to-ports 15006
```

Each line that starts with `-A` is a rule, and `-j` says where to go next: to another list of rules, or to a port. A `!` means "not". So read them as a path:

* **A call out** starts at `OUTPUT`, goes to `ISTIO_OUTPUT`, and ends at port **15001**.
* **A call in** starts at `PREROUTING`, goes to `ISTIO_PRERT`, and ends at port **15006**. But not when it was going to port 15008 (`! --dport 15008`), which is the port of the encrypted tunnel. Such a call arrives there directly.
* **A call from ztunnel to another pod** has the mark `0x539`. The rules for 15001 and 15006 only take calls without it: `! --mark 0x539/0xfff`.
* **A call from ztunnel to the application in the pod** matches `-o lo`: it stays inside the pod. `ACCEPT` means: let it through, and change nothing. We need this one when the call arrives at `httpbin`.

So port 15006 only gets calls that aren't encrypted, for example from a pod outside the mesh.

### The ports that ztunnel listens on

The rules sent the call to port 15001 of the pod. But there is no proxy in this pod, so who listens there? Print the open ports, with one more temporary container:

```bash
kubectl debug -n traffic-flow $(kubectl get pod -n traffic-flow -l app=curl -o name) --image=docker.io/istio/proxyv2:1.32.2 --profile=netadmin -c ports -- ss -ltn
```

Its log has the answer:

```bash
kubectl logs -n traffic-flow deploy/curl -c ports
```

There should be five lines. The last three are the ports from above:

```text
State  Recv-Q Send-Q Local Address:Port  Peer Address:PortProcess
LISTEN 0      128        127.0.0.1:15053      0.0.0.0:*          
LISTEN 0      128            [::1]:15053         [::]:*          
LISTEN 0      128                *:15001            *:*          
LISTEN 0      128                *:15006            *:*          
LISTEN 0      128                *:15008            *:*          
```

Neither `curl` nor our temporary container opened these ports. It was ztunnel: `istio-cni-node` gives it access to the network of the pod, and ztunnel [opens its ports in there](https://istio.io/latest/docs/ambient/architecture/traffic-redirection/). So it runs outside the pod, but listens inside. Port 15053 is also from ztunnel: it answers the DNS lookups of the pod, which turn a name such as `httpbin` into an address.

### Service: where the call was going

From here on, we ask ztunnel, with [`istioctl ztunnel-config`](https://istio.io/latest/docs/reference/commands/istioctl/#istioctl-ztunnel-config). It got the call on port 15001, and asks Linux where that was going before the rules changed it: to the address of our `Service`. So look at the services it knows. The `--service-namespace` option leaves out the ones of other namespaces:

```bash
istioctl ztunnel-config services --service-namespace traffic-flow
```

There should be one:

```text
NAMESPACE    SERVICE NAME SERVICE VIP  WAYPOINT ENDPOINTS
traffic-flow httpbin      10.96.212.37 None     2/2
```

* **`SERVICE VIP`** is the address of the `Service`. This is how ztunnel recognises our call.
* **`WAYPOINT`** is `None`, because we didn't add one yet. So ztunnel picks a pod itself.
* **`ENDPOINTS`** says how many pods are ready: two out of two.

We didn't say which ztunnel to ask. There is one on every node, but they all know the same services and pods.

### Workload: which pod

A workload is a pod, for ztunnel. Ask for the ones in our namespace:

```bash
istioctl ztunnel-config workloads --workload-namespace traffic-flow
```

There should be three, the pods of both applications:

```text
NAMESPACE    POD NAME                ADDRESS     NODE                WAYPOINT PROTOCOL
traffic-flow curl-c54f9f4cf-trh67    10.244.2.32 istio-local-worker  None     HBONE
traffic-flow httpbin-6d957cd7f-7f946 10.244.2.31 istio-local-worker  None     HBONE
traffic-flow httpbin-6d957cd7f-vzqnl 10.244.1.20 istio-local-worker2 None     HBONE
```

ztunnel picks one of the two `httpbin` pods for each call, which Kubernetes did before we added the mesh. The last column says how to send it:

* **`HBONE`** means that the pod is in the mesh, so ztunnel uses the encrypted tunnel, to port 15008 of the pod.
* **`TCP`** would mean that it isn't. Then ztunnel sends the call as it is, not encrypted.

### The other side

The call now arrives at one of the `httpbin` pods, on port 15008. The rules leave that port alone, and ztunnel listens there too: the one on the node of that pod. It takes the call out of the tunnel, and sends it to the application, on port 8080. You can see both sides in the log of ztunnel. Make the call again:

```bash
kubectl exec -n traffic-flow deploy/curl -c curl -- curl -s http://httpbin/hostname
```

One of the two pods should answer:

```text
{
  "hostname": "httpbin-6d957cd7f-7f946"
}
```

Then read the last 10 seconds of the log, from all nodes:

```bash
kubectl logs -n istio-system -l app=ztunnel --since=10s
```

There should be two lines for our call, maybe between those of other calls. If you don't see them, make the call again, and read the log right after it:

```text
2026-12-30T07:31:20.413837Z	info	access	connection complete	src.addr=10.244.2.32:56674 src.workload="curl-c54f9f4cf-trh67" src.namespace="traffic-flow" src.identity="spiffe://cluster.local/ns/traffic-flow/sa/curl" src.cluster="Kubernetes" dst.addr=10.244.2.31:15008 dst.hbone_addr=10.244.2.31:8080 dst.service="httpbin.traffic-flow.svc.cluster.local" dst.workload="httpbin-6d957cd7f-7f946" dst.namespace="traffic-flow" dst.identity="spiffe://cluster.local/ns/traffic-flow/sa/httpbin" dst.cluster="Kubernetes" direction="inbound" bytes_sent=239 bytes_recv=79 duration="1ms"
2026-12-30T07:31:20.414003Z	info	access	connection complete	src.addr=10.244.2.32:49852 src.workload="curl-c54f9f4cf-trh67" src.namespace="traffic-flow" src.identity="spiffe://cluster.local/ns/traffic-flow/sa/curl" src.cluster="Kubernetes" dst.addr=10.244.2.31:15008 dst.hbone_addr=10.244.2.31:8080 dst.service="httpbin.traffic-flow.svc.cluster.local" dst.workload="httpbin-6d957cd7f-7f946" dst.namespace="traffic-flow" dst.identity="spiffe://cluster.local/ns/traffic-flow/sa/httpbin" dst.cluster="Kubernetes" direction="outbound" bytes_sent=79 bytes_recv=239 duration="2ms"
```

It is one call, seen twice. The `outbound` line is ztunnel taking the call over from `curl`, and the `inbound` line is ztunnel delivering it to `httpbin`:

* **`dst.service`** is where the call was going: our `Service`.
* **`dst.workload`** is the pod that ztunnel picked, the one that answered.
* **`dst.addr`** is where the tunnel goes: to that pod, on port 15008.
* **`dst.hbone_addr`** is where the call inside the tunnel goes: to the same pod, on port 8080. That is the application.

There is no path in these lines, because ztunnel doesn't read the HTTP. So it can't rewrite one either. Call the path that `httpbin` doesn't have. The `-i` option also shows the status of the response:

```bash
kubectl exec -n traffic-flow deploy/curl -c curl -- curl -s -i http://httpbin/hello
```

It should fail with a 404:

```text
HTTP/1.1 404 Not Found
Access-Control-Allow-Credentials: true
Access-Control-Allow-Origin: *
Content-Type: text/plain; charset=utf-8
X-Content-Type-Options: nosniff
Date: Wed, 30 Dec 2026 07:31:32 GMT
Content-Length: 19

404 page not found
```

### Add a waypoint

For that, we need the waypoint. Create it:

```bash
kubectl apply -n traffic-flow -f waypoint.yaml
```

Wait until its pod runs:

```bash
kubectl rollout status -n traffic-flow deployment/waypoint
```

It should end with this line:

```text
deployment "waypoint" successfully rolled out
```

A label on the `Service` sends its calls to the waypoint:

```bash
kubectl label -n traffic-flow service httpbin istio.io/use-waypoint=waypoint
```

ztunnel should know about it now. Ask for the services again:

```bash
istioctl ztunnel-config services --service-namespace traffic-flow
```

The line of `httpbin` should have the name of our waypoint. The waypoint has a `Service` of its own, so that one is new:

```text
NAMESPACE    SERVICE NAME SERVICE VIP  WAYPOINT ENDPOINTS
traffic-flow httpbin      10.96.212.37 waypoint 2/2
traffic-flow waypoint     10.96.235.69 None     1/1
```

So for a call to `httpbin`, ztunnel no longer picks a pod itself. It sends the call to the waypoint, through the same kind of tunnel.

### Route: which rule matches

From here on, we ask the waypoint. It is an Envoy, so we use [`istioctl proxy-config`](https://istio.io/latest/docs/reference/commands/istioctl/#istioctl-proxy-config), as you would for a sidecar. The call comes in through the tunnel, and the waypoint has a route for every `Service` that uses it. Ask for ours, and keep the quotes, because `|` means something else to your terminal:

```bash
istioctl proxy-config routes deploy/waypoint -n traffic-flow --name "inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local"
```

There should be one line:

```text
NAME                                                           VHOST NAME          DOMAINS     MATCH     VIRTUAL SERVICE
inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local     inbound|http|80     *           /*        
```

* **`NAME`** has a few parts, separated by `|`: `inbound-vip`, the port, the name of the port, and the host.
* **`MATCH`** is the path. `/*` means every path, so all calls go the same way.
* **`VIRTUAL SERVICE`** is empty, because we didn't add a route yet.

Now add the `HTTPRoute`, which rewrites the path:

```bash
kubectl apply -n traffic-flow -f httpbin-http-route.yaml
```

Make the same call again:

```bash
kubectl exec -n traffic-flow deploy/curl -c curl -- curl -s http://httpbin/hello
```

This time, you should get the name of a pod:

```text
{
  "hostname": "httpbin-6d957cd7f-7f946"
}
```

Then look at the route again:

```bash
istioctl proxy-config routes deploy/waypoint -n traffic-flow --name "inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local"
```

It should have two lines now, one for each rule in our file. If you still see the old line too, with an empty last column, wait a minute and try again: the waypoint keeps the old route for a while, for calls that are still busy.

```text
NAME                                                           VHOST NAME          DOMAINS     MATCH      VIRTUAL SERVICE
inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local     inbound|http|80     *           /hello     traffic-flow~80~httpbin.traffic-flow.svc.cluster.local.traffic-flow
inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local     inbound|http|80     *           /*         traffic-flow~80~httpbin.traffic-flow.svc.cluster.local.traffic-flow
```

Envoy tries them from top to bottom, and takes the first one that matches. The last column is filled now, but not with the name of our `HTTPRoute`. For its own use, istiod turns an `HTTPRoute` into a [`VirtualService`](https://istio.io/latest/docs/reference/config/networking/virtual-service/), Istio's own type for these rules, and this is the name it gave it. This is how you check that an `HTTPRoute` arrived at the waypoint, and isn't only stored in Kubernetes.

### Cluster: which service

Both rules send the call to the same place: the `Service` `httpbin`. For Envoy, that is a cluster. Look it up by the full name of the `Service`:

```bash
istioctl proxy-config clusters deploy/waypoint -n traffic-flow --fqdn httpbin.traffic-flow.svc.cluster.local
```

There should be one:

```text
SERVICE FQDN                               PORT     SUBSET     DIRECTION       TYPE     DESTINATION RULE
httpbin.traffic-flow.svc.cluster.local     80       http       inbound-vip     EDS      
```

`inbound-vip` means that it's for calls that were going to the address of the `Service`. The type, `EDS`, stands for Endpoint Discovery Service: the cluster doesn't hold the addresses itself, but gets them from istiod, which keeps them up to date.

### Endpoint: which pod

The cluster has the same name as the route. With that name, ask for the addresses in the cluster:

```bash
istioctl proxy-config endpoints deploy/waypoint -n traffic-flow --cluster "inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local"
```

There should be two:

```text
ENDPOINT                                       STATUS      OUTLIER CHECK     CLUSTER
envoy://connect_originate/10.244.1.20:8080     HEALTHY     OK                inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local
envoy://connect_originate/10.244.2.31:8080     HEALTHY     OK                inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local
```

Each line is a pod: its IP address, and port 8080, the `targetPort`. They are the addresses that ztunnel showed for the two `httpbin` pods. `connect_originate` means that the waypoint sends the call through the encrypted tunnel as well.

Envoy picks one of them for each call. From there, it goes as before: the call arrives at the pod on port 15008, and ztunnel hands it to `httpbin`.

### Find a broken call

Now we use the same steps to find a problem. Stop all `httpbin` pods:

```bash
kubectl scale -n traffic-flow deployment/httpbin --replicas=0
```

Check that only `curl` and the waypoint are left:

```bash
kubectl get pod -n traffic-flow
```

If you still see others, wait a few seconds and try again:

```text
NAME                        READY   STATUS    RESTARTS   AGE
curl-c54f9f4cf-trh67        1/1     Running   0          3m47s
waypoint-6457f5d5c4-l7h79   1/1     Running   0          2m3s
```

Then make the call:

```bash
kubectl exec -n traffic-flow deploy/curl -c curl -- curl -s -i http://httpbin/hello
```

It should fail with a 503:

```text
HTTP/1.1 503 Service Unavailable
content-length: 19
content-type: text/plain
date: Wed, 30 Dec 2026 07:33:47 GMT
server: istio-envoy
x-envoy-decorator-operation: httpbin.traffic-flow.svc.cluster.local:80/hello

no healthy upstream
```

There is no application left that could send this answer. It comes from the waypoint: `no healthy upstream` means that it has nowhere to send the call. To see why, follow the call again. First, the service in ztunnel:

```bash
istioctl ztunnel-config services --service-namespace traffic-flow
```

It should still have the waypoint, so the call gets there. But the last column of `httpbin` is `0/0`, so there are no pods:

```text
NAMESPACE    SERVICE NAME SERVICE VIP  WAYPOINT ENDPOINTS
traffic-flow httpbin      10.96.212.37 waypoint 0/0
traffic-flow waypoint     10.96.235.69 None     1/1
```

In the waypoint, the route should still be there:

```bash
istioctl proxy-config routes deploy/waypoint -n traffic-flow --name "inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local"
```

It should have both rules:

```text
NAME                                                           VHOST NAME          DOMAINS     MATCH      VIRTUAL SERVICE
inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local     inbound|http|80     *           /hello     traffic-flow~80~httpbin.traffic-flow.svc.cluster.local.traffic-flow
inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local     inbound|http|80     *           /*         traffic-flow~80~httpbin.traffic-flow.svc.cluster.local.traffic-flow
```

And the cluster, as the `Service` still exists:

```bash
istioctl proxy-config clusters deploy/waypoint -n traffic-flow --fqdn httpbin.traffic-flow.svc.cluster.local
```

Nothing should have changed here either:

```text
SERVICE FQDN                               PORT     SUBSET     DIRECTION       TYPE     DESTINATION RULE
httpbin.traffic-flow.svc.cluster.local     80       http       inbound-vip     EDS      
```

That leaves the endpoints:

```bash
istioctl proxy-config endpoints deploy/waypoint -n traffic-flow --cluster "inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local"
```

This should be an empty list, and that is the problem:

```text
ENDPOINT     STATUS     OUTLIER CHECK     CLUSTER
```

The log of the waypoint tells the same story in one line:

```bash
kubectl logs -n traffic-flow deploy/waypoint --tail=1
```

It should be about our last call. If it isn't, wait a few seconds and try again:

```text
[2026-12-30T07:33:47.582Z] "GET /hello HTTP/1.1" 503 UH no_healthy_upstream - "-" 0 19 0 - "-" "curl/8.16.0" "4f85d99d-9b98-4dba-a081-f86be4431c9c" "httpbin" "-" inbound-vip|80|http|httpbin.traffic-flow.svc.cluster.local - 10.96.212.37:80 10.244.2.32:41086 - traffic-flow.httpbin.0
```

You can find every step in it:

| In the log | Step |
| --- | --- |
| `10.96.212.37:80` | where `curl` was going: the `Service` |
| `traffic-flow.httpbin.0` | the route: the first rule of our `HTTPRoute`, counted from 0 |
| `inbound-vip\|80\|http\|httpbin.traffic-flow.svc.cluster.local` | the cluster |
| `"-"`, right before the cluster | the endpoint: none |
| `503 UH` | the result. [`UH`](https://www.envoyproxy.io/docs/envoy/latest/configuration/advanced/substitution_formatter#config-access-log-format-response-flags) stands for "no healthy upstream" |

So the log says at which step a call stopped, and `istioctl` shows what the proxy knows about that step.

> [!NOTE]
> Without a waypoint, you don't get a 503. ztunnel can't send an HTTP answer, so it closes the connection, and `curl` fails with "Connection reset by peer". The reason is then in the log of ztunnel: `no healthy upstream`.

Start the pods again:

```bash
kubectl scale -n traffic-flow deployment/httpbin --replicas=2
```

Wait until they are ready:

```bash
kubectl rollout status -n traffic-flow deployment/httpbin
```

It should end with this line:

```text
deployment "httpbin" successfully rolled out
```

Then make the call one last time:

```bash
kubectl exec -n traffic-flow deploy/curl -c curl -- curl -s http://httpbin/hello
```

It should work again, with the name of a new pod:

```text
{
  "hostname": "httpbin-6d957cd7f-l9j5d"
}
```

### Clean up

Delete the namespace, with everything in it, and keep the cluster with Istio:

```bash
kubectl delete namespace traffic-flow
```

Or delete the cluster, with everything in it:

```bash
kind delete cluster --name istio-local
```

In this tutorial you learned how network rules hand a call to ztunnel on both sides, and how to follow it from there. `istioctl ztunnel-config` shows the service that the call was going to, and the pods it can go to. With a waypoint, `istioctl proxy-config` shows the route that matches, the cluster it goes to, and the endpoint that answers. When a call fails, the same commands show you at which step it stops.

In sidecar mode, there is no ztunnel or waypoint on the way: every pod has a proxy of its own, which does the work of both. The [sidecar traffic flow example](../istio-sidecar-traffic-flow/README.md) follows the same call there, so you can compare both modes.

If you have a question or found a mistake, open an [issue](https://github.com/code-not-found/service-mesh-istio/issues) or start a [discussion](https://github.com/code-not-found/service-mesh-istio/discussions).
