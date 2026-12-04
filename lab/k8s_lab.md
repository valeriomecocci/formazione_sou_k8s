# Lab Kubernetes 

Laboratorio Kubernetes "da zero" su minikube, in parallelo a *The Kubernetes Book* di Nigel Poulton, con spunti dagli esercizi di [devops-exercises](https://github.com/bregman-arie/devops-exercises/blob/master/topics/kubernetes/README.md).

Approccio **dichiarativo**: ogni oggetto è un manifest YAML versionato nel repo, applicato con `kubectl apply`. Il workload è la app Flask del repo (`app.py`, risponde `hello world` su `/`, porta **5000**), immagine `valeriomecocci/flask-app`.

Metodo usato in ogni modulo: concetto → manifest scritto a mano → `apply` e osservazione → **rompere qualcosa di proposito** e diagnosticare → aggancio alle pratiche DevOps (pipeline Jenkins, chart Helm).

| # | Modulo | Cosa impari | Obiettivo con la Flask App |
|---|---|---|---|
| 0 | Ambiente | minikube, kubeconfig, context, architettura (control plane, nodo, kubelet) | Cluster sano e leggibile |
| 1 | Pod | Anatomia di un manifest (apiVersion, kind, metadata, spec), ciclo di vita, restart | La app gira in un Pod singolo |
| 2 | Namespace e label | Isolamento, selector, -n, -l | Pod nel namespace formazione-sou |
| 3 | Deployment | ReplicaSet, self-healing, scaling, rolling update, rollback | 3 repliche, update tra due tag Git |
| 4 | Service | ClusterIP / NodePort, endpoint, DNS interno | App raggiungibile dentro e fuori il cluster |
| 5 | Probe e risorse | Liveness/readiness, requests/limits | Collegato al dimensionamento che fate in certificazione |
| 6 | ConfigMap e Secret | Env var, volumi, perché un Secret non è cifrato | Messaggio "hello" configurabile senza rebuild |
| 7 | Ingress | Ingress controller (addon minikube), regole host/path | http://flask.local |
| 8 | Storage | Volume, PV, PVC, StorageClass | Dati che sopravvivono al Pod |
| 9 | StatefulSet | Identità stabile, headless Service | Su un DB di esempio, non sulla Flask |
| 10 | RBAC | ServiceAccount, Role, RoleBinding | Gli stessi permessi che servono a Jenkins per fare deploy |
| 11 | Chiusura del cerchio | Confronto manifest vs template Helm | Rileggi il tuo chart capendo ogni riga |


---

## 00 - Ambiente e architettura

### Lo stack del laboratorio

```
Mac (macOS)
 └─ Colima (VM Linux, Virtualization.Framework, 2 CPU / 3 GiB)
     └─ Docker
         └─ container "minikube" (IP 192.168.49.2 sulla rete Docker della VM)
             └─ kubelet + control plane → Pod
```
minikube v1.38.1 · Kubernetes v1.35.1 · driver docker · un solo nodo (control plane e worker insieme).

Questo annidamento spiega molti comportamenti del lab: dal Mac **non si vede** la rete `192.168.49.0/24`, che esiste solo dentro la VM. Tutto ciò che è raggiungibile dal Mac lo è grazie a porte pubblicate su `127.0.0.1` o a tunnel (vedi modulo 04).

### Architettura: chi fa cosa

```
 kubectl ──HTTPS/REST──▶ kube-apiserver ◀──▶ etcd (stato desiderato)
                              ▲
              ┌───────────────┼────────────────┐
         scheduler    controller-manager     kubelet (sul nodo)
```

- **kube-apiserver**: l'unico punto di accesso. Tutti i componenti parlano solo con lui, ed è l'unico che legge e scrive in etcd.
- **etcd**: database chiave/valore con lo stato del cluster.
- **scheduler**: osserva i Pod senza nodo e **sceglie il nodo** (scrive `spec.nodeName`). Non avvia nulla e non parla con i nodi.
- **controller-manager**: i loop di riconciliazione ("voglio 3 repliche, ne vedo 2, ne creo una").
- **kubelet**: servizio systemd sul nodo (non è un Pod). Esegue i container dei Pod assegnati al suo nodo, tramite il runtime.
- **kube-proxy** (DaemonSet, un Pod per nodo): scrive le regole di rete per i Service.
- **coredns** (Deployment): DNS interno del cluster.
- **storage-provisioner**: addon di minikube per i volumi.

L'idea centrale dell'approccio dichiarativo: un manifest **dichiara lo stato desiderato**, che viene salvato in etcd; i controller lavorano in loop per far coincidere la realtà con quello stato.

### Come avviene la creazione di un Pod (asincrona)

```
1. kubectl ──POST pod──▶ apiserver ──salva──▶ etcd        (nodeName vuoto)
   kubectl ◀──201 Created──                               ← il client ha finito qui
2. scheduler ──watch──▶ "pod senza nodo" ──▶ scrive nodeName=minikube
3. kubelet   ──watch──▶ "pod per me" ──▶ runtime: pull immagine, avvio container
   kubelet ──status Running──▶ apiserver ──▶ etcd
```
L'API server **non chiama** lo scheduler e non aspetta il nodo: risponde subito dopo il salvataggio. Scheduler e kubelet sono loro a osservare l'API server (*watch*).

### Passaggi

**A. Come kubectl trova il cluster**
```bash
kubectl config view --minify   # clusters (dove), users (chi, con quali certificati), contexts (coppia + namespace)
kubectl cluster-info
```
Il `server:` è `https://127.0.0.1:32771`, non `192.168.49.2:8443`: minikube pubblica la porta dell'API server sul localhost (verificabile con `docker port minikube`), e Colima la porta sul Mac.

**B. kubectl è solo un client REST**
```bash
kubectl get nodes -v=6     # ultima riga: verb="GET" url=".../api/v1/nodes" status="200 OK"
kubectl get nodes -v=8     # anche header e body
kubectl get --raw /api/v1/namespaces   # il body JSON grezzo
```
Le altre righe di `-v=6` sono log interni (formato klog: livello, data, PID, file sorgente). Nel JSON si vedono `kind: NamespaceList`, `items`, `resourceVersion` (versione dell'oggetto in etcd) e `managedFields` (chi ha scritto quale campo).

**C. I componenti dal vivo**
```bash
kubectl get pods -n kube-system -o wide     # -n: namespace; -o wide: colonne IP e NODE
minikube ssh
ls /etc/kubernetes/manifests/               # static pod
sudo systemctl status kubelet --no-pager    # il kubelet è un servizio
exit
```
- I componenti del control plane sono **static pod**: YAML che il kubelet avvia da solo, senza scheduler. È così che il cluster si avvia senza ancora avere un cluster.
- **Il nome rivela chi ha creato il Pod**: `etcd-minikube` (nome nodo) = static pod; `coredns-7d764666f9-5bs76` (hash + suffisso) = Deployment; `kube-proxy-l2l6d` (solo suffisso) = DaemonSet.
- Quasi tutti hanno l'IP del nodo (`hostNetwork`), mentre `coredns` ha un IP della rete dei Pod (`10.244.x.x`).

**D. Cosa espone l'API**
```bash
kubectl api-resources
kubectl explain pod.spec.containers   # documentazione dello schema, presa dal cluster
```

**E. Esperimento: togliere lo scheduler**
```bash
minikube ssh -- sudo mv /etc/kubernetes/manifests/kube-scheduler.yaml /tmp/
kubectl run sonda --image=nginx
kubectl get pod sonda            # Pending
minikube ssh -- sudo mv /tmp/kube-scheduler.yaml /etc/kubernetes/manifests/
kubectl get pod sonda -o wide    # Running, NODE=minikube, AGE continua: è lo stesso Pod
kubectl delete pod sonda
```
Il Pod esiste in etcd ma nessuno gli assegna un nodo. Il nodo c'era: mancava **chi lo sceglie**.
- Pending **senza eventi** → nessuno sta schedulando.
- Pending con evento **`FailedScheduling`** → lo scheduler c'è, ma nessun nodo è adatto (il motivo è nell'evento; visto nel modulo 05).

---

## 01 - Pod

### Logica

- Il **Pod** è l'unità minima che Kubernetes schedula. Non si schedula un container: si schedula un Pod che contiene uno o più container.
- I container di un Pod condividono **rete** (stesso IP, stesso `localhost`, stesse porte) e possono condividere volumi. Per questo un Pod gira sempre interamente su **un solo nodo**.
- **Il Pod è mortale**: il kubelet riavvia i *container* che terminano (`restartPolicy: Always`), ma un Pod cancellato non rinasce. Per questo esistono i Deployment.
- **Il Pod è quasi immutabile**: si possono cambiare pochi campi (es. `image`); per il resto si cancella e ricrea.
- Campi obbligatori di ogni oggetto: `apiVersion`, `kind`, `metadata`. `spec` = stato desiderato (lo scrivi tu), `status` = stato reale (lo scrive Kubernetes).
- `containerPort` è **informativo**: non apre né blocca porte.
- Con il tag `latest` il default è `imagePullPolicy: Always`, perché Kubernetes non può sapere se `latest` è cambiato. Uno dei motivi per usare tag versionati (i tag Git della pipeline).

```yaml
apiVersion: v1                  # gruppo core, versione v1
kind: Pod
metadata:
  name: flask
  labels:
    app: flask
spec:
  containers:
    - name: flask               # nome del container dentro il Pod
      image: valeriomecocci/flask-app:latest
      ports:
        - containerPort: 5000
```

### Passaggi

**A. Schema e validazione**
```bash
kubectl explain pod.spec.containers.ports
kubectl apply -f lab/01-pod/pod.yaml --dry-run=server   # l'API server valida senza salvare
```

**B. Creazione, osservando cosa viaggia**
```bash
kubectl apply -f lab/01-pod/pod.yaml -v=8 2>&1 | grep -E 'verb=|Body'
kubectl get pod flask -o wide -w        # Pending → ContainerCreating → Running
```
Client: kubectl. Server: kube-apiserver.
```
→ GET  /api/v1/namespaces/default/pods/flask   ← 404 Not Found   ("esiste già?")
→ POST /api/v1/namespaces/default/pods (body: il manifest in JSON)   ← 201 Created (l'oggetto completo)
```
Se l'oggetto esiste già: GET 200 → kubectl confronta → **PATCH**. È la differenza dichiarativa: `apply` decide da solo se creare o aggiornare.

**C. Ispezionare**
```bash
kubectl describe pod flask      # riepilogo + eventi: Scheduled, Pulling, Pulled, Created, Started
kubectl get pod flask -o yaml   # oggetto completo: i default aggiunti e la sezione status
kubectl logs flask              # stdout/stderr del container
kubectl exec -it flask -- sh    # shell nel container; hostname = nome del Pod
```
`describe` è il primo comando di diagnosi. `-o yaml` mostra la differenza tra il tuo file (stato desiderato) e l'oggetto completo.

**D. Raggiungere l'app dal Mac**
```bash
kubectl port-forward pod/flask 8080:5000
curl localhost:8080     # → hello world
```
`pod/flask` = risorsa di tipo Pod chiamata `flask` (sintassi `tipo/nome`). Il tunnel va Mac → API server → kubelet → **porta 5000 della rete del Pod** (non un container specifico: risponde chi ascolta su quella porta). Solo per debug.

**E. Killing containers: container vs Pod**
```bash
minikube ssh -- docker ps --filter name=k8s_flask_flask --format '{{.ID}} {{.Names}}'
minikube ssh -- docker kill <ID>
kubectl get pod flask -w         # RESTARTS 1, stesso nome, stessa età
minikube ssh -- docker ps -a --filter name=k8s_flask_flask   # due container: uno Exited, uno Up
kubectl delete pod flask         # SIGTERM, grace period 30s, poi SIGKILL
kubectl get pods                 # sparito, nessuno lo ricrea
```
Dopo il kill, `exec` entra nel **nuovo container**: l'hostname è ancora `flask` perché il Pod non è cambiato.

**F. Rompere: immagine sbagliata**
Tag `non-esiste` → `ErrImagePull` → `ImagePullBackOff` (il kubelet riprova con attese crescenti; il motivo è negli eventi). Ripristinato il tag basta riapplicare: `image` è modificabile.

**G. Rompere: immutabilità**
Cambio di `containerPort` → `apply` rifiutato (*pod updates may not change fields other than...*). Serve `delete` + `apply`.

**H. Due container, un Pod**
```yaml
    - name: sidecar
      image: curlimages/curl          # immagine ufficiale di curl
      command: ["sleep", "3600"]      # altrimenti terminerebbe subito
```
```bash
kubectl exec flask-sidecar -c sidecar -- curl -s localhost:5000   # stesso localhost
kubectl logs flask-sidecar -c flask                               # -c: quale container
kubectl delete -f lab/01-pod/                                      # cancella gli oggetti di tutti i file
```

**Extra. CrashLoopBackOff**
Il processo del container termina, il kubelet lo riavvia, termina di nuovo... con attese crescenti (10s, 20s, 40s, fino a 5 min). Il Pod esiste ed è schedulato, ma il processo continua a morire. Se invece l'app resta viva ma risponde male, **non** c'è CrashLoopBackOff: serve una liveness probe (modulo 05).
```yaml
      command: ["python", "app_che_non_esiste.py"]
```
```bash
kubectl describe pod flask-crash | grep -A5 "Last State"   # Reason e Exit Code
kubectl logs flask-crash --previous                         # log del container crashato
kubectl logs flask-crash                                    # alternativa se --previous fallisce
```

| Exit code | Significato |
|---|---|
| `1`, `2` | errore dell'applicazione |
| `127` | comando non trovato |
| `137` | SIGKILL, spesso `OOMKilled` |
| `0` | terminato "bene", ma riavviato comunque con `restartPolicy: Always` |

---

## 02 - Namespace e label

### Logica

- **Namespace**: partizione logica del cluster.
  - Isola i **nomi** (due Pod `flask` in namespace diversi).
  - È il confine per RBAC e quote.
  - **Non isola la rete**: un Pod in `lab-dev` raggiunge un Pod in `lab-prod` (servono le NetworkPolicy).
- Oggetti **namespaced** (Pod, Service, ConfigMap...) e **cluster-scoped** (Node, Namespace, PersistentVolume).
- Nomi dei namespace: validi come nomi DNS (minuscole, numeri, trattini; niente `_`). Per questo il repo è `formazione_sou_k8s` ma il namespace è `formazione-sou`.
- **Label**: etichetta chiave/valore *attaccata a un oggetto* (`metadata.labels`). Non è unica.
- **Selector**: una *ricerca* sulle label. Sta in chi cerca: nel comando (`-l`) o nei manifest di Deployment e Service (`spec.selector`). Un Pod ha label, non selector.
- Analogia: la label è l'adesivo sulla scatola, il selector è "portami tutte le scatole con l'adesivo *flask*".
- **Annotation**: metadati descrittivi, non selezionabili.
- È il collante di Kubernetes: nessun oggetto ne conosce un altro per nome, si trovano tramite label.

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: lab-dev
  labels:
    env: dev
---                               # più oggetti nello stesso file
apiVersion: v1
kind: Pod
metadata:
  name: flask
  namespace: lab-dev              # namespace scritto nel manifest: il file dice dove va
  labels:
    app: flask
    env: dev
  annotations:
    description: "Pod di esercizio"
spec:
  containers:
    - name: flask
      image: valeriomecocci/flask-app:latest
```

### Passaggi

**A. Esplorare**
```bash
kubectl get ns                              # default, kube-system, kube-public, kube-node-lease (heartbeat dei nodi)
kubectl api-resources --namespaced=true
kubectl api-resources --namespaced=false
```

**B. Namespace dichiarativi**
```bash
kubectl apply -f lab/02-namespace-labels/namespaces.yaml
kubectl get ns --show-labels                # c'è anche kubernetes.io/metadata.name, aggiunta da Kubernetes
```

**C. Stesso nome, namespace diversi**
```bash
kubectl apply -f lab/02-namespace-labels/pods.yaml
kubectl get pods            # vuoto: guarda in default (l'errore più comune)
kubectl get pods -n lab-dev
kubectl get pods -A         # tutti i namespace, colonna NAMESPACE
```

**D. Label e selector**
```bash
kubectl get pods -A --show-labels
kubectl get pods -A -L env,tier             # -L: una colonna per chiave
kubectl get pods -A -l env=dev              # -l: filtra
kubectl get pods -A -l env!=prod
kubectl get pods -A -l app=flask,env=prod   # virgola = AND
kubectl get pods -A -l 'env in (dev,prod)'  # set-based
kubectl get pods -A -l tier                 # la chiave esiste
kubectl get pods -A -l '!tier'              # la chiave non esiste
kubectl logs -n lab-dev -l app=flask        # i selector valgono anche per logs, delete...
```

**E. Label imperative e drift**
```bash
kubectl label pod flask -n lab-dev owner=valerio
kubectl apply -f lab/02-namespace-labels/pods.yaml   # owner sopravvive
kubectl label pod flask -n lab-dev owner-            # trattino = rimuovi
```
`apply` gestisce solo i campi che ha scritto lui. La modifica manuale resta nel cluster ma non è nel repo: **drift**. Per questo le modifiche si fanno nei file versionati (gli strumenti GitOps esistono per rilevarlo).

**F. I namespace non isolano la rete**
```bash
kubectl get pod flask -n lab-prod -o wide
kubectl run sonda -n lab-dev --rm -it --image=curlimages/curl --restart=Never -- curl -s <IP>:5000
```
Risponde `hello world`: dev raggiunge prod. `--rm` cancella il Pod alla fine, `--restart=Never` crea un Pod semplice.

**G. Rompere**
- `kubectl apply -f pods.yaml -n default` su file con `namespace: lab-dev` → conflitto, kubectl rifiuta. `-n` vale solo per i manifest senza namespace.
- Namespace `lab_test` → nome non valido.

**H. Cancellazione a cascata**
```bash
kubectl delete ns lab-dev   # sparisce anche tutto ciò che contiene
```

---

## 03 - Deployment

### Logica

```
Deployment  ── gestisce le versioni: rolling update, rollback, history
    │ crea
ReplicaSet  ── garantisce N repliche identiche: self-healing, scaling
    │ crea
Pod × N
```

- Il **ReplicaSet** riconcilia il numero di Pod, ma non sa fare aggiornamenti. Non si crea a mano.
- Il **Deployment**, quando cambi il **template** (es. l'immagine), crea un **nuovo** ReplicaSet e sposta gradualmente le repliche dal vecchio al nuovo. I vecchi ReplicaSet restano a 0 repliche: sono la storia per il rollback.
- Cambiare `replicas` **non** crea un nuovo ReplicaSet: il template non cambia.
- Il ReplicaSet conta i Pod che **matchano il suo selector**, non quelli che ha creato.

**Tre gruppi di label, indipendenti:**
```yaml
metadata:
  labels:
    app: flask            # ① label del DEPLOYMENT (non passa ai Pod, il selector non la usa)
spec:
  selector:
    matchLabels:
      app: flask-hello    # ③ ricerca: quali Pod sono miei (immutabile)
  template:
    metadata:
      labels:
        app: flask-hello  # ② label copiate sui POD: deve coincidere con ③
```
`kubectl get` mostra i **nomi**, non le label: per vederle servono `--show-labels` o `-L`.

```yaml
apiVersion: apps/v1                 # gruppo "apps"
kind: Deployment
metadata:
  name: flask-deploy
  namespace: lab
  labels:
    app: flask
  annotations:
    kubernetes.io/change-cause: "prima versione v1"   # compare in rollout history
spec:
  replicas: 3
  revisionHistoryLimit: 5           # vecchi ReplicaSet conservati per il rollback
  minReadySeconds: 5                # pronto da 5s = disponibile
  selector:
    matchLabels:
      app: flask-hello
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1                   # max replicas + 1 Pod durante l'update
      maxUnavailable: 0             # mai sotto 3 disponibili: zero downtime
  template:                         # lo stampo dei Pod: un Pod spec senza nome
    metadata:
      labels:
        app: flask-hello
    spec:
      containers:
        - name: flask-container
          image: valeriomecocci/flask-app:v1
          ports:
            - containerPort: 5000
```

### Passaggi

**A. Creazione e gerarchia**
```bash
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl get deploy,rs,pods -n lab
kubectl get deploy,rs,pods -n lab --show-labels
```
Nomi: `deployment.apps/flask-deploy` (`.apps` = gruppo API) → `flask-deploy-7577cb7c74` (nome deploy + hash del template) → `flask-deploy-7577cb7c74-jzp4k` (nome RS + suffisso casuale). È lo stesso schema di `coredns-xxx-yyy`: anche CoreDNS è un Deployment.

| Deployment | | ReplicaSet | |
|---|---|---|---|
| `READY` | pronti / desiderati | `DESIRED` | Pod che deve avere |
| `UP-TO-DATE` | Pod con il template attuale | `CURRENT` | Pod esistenti (qualsiasi stato) |
| `AVAILABLE` | pronti da `minReadySeconds` | `READY` | Pod pronti |

La label `pod-template-hash`, aggiunta dal Deployment, fa sì che ogni ReplicaSet riconosca solo i propri Pod quando due versioni convivono.
```bash
kubectl get pod <pod> -n lab -o jsonpath='{.metadata.ownerReferences[0].kind}/{.metadata.ownerReferences[0].name}{"\n"}'
```
`ownerReferences`: il Pod appartiene al ReplicaSet, il ReplicaSet al Deployment. È la catena della cancellazione a cascata.

**B. Self-healing**
```bash
kubectl get pods -n lab -l app=flask-hello -w   # label dei POD (②), non del Deployment
kubectl delete pod <pod> -n lab
```
Un Pod va in `Terminating` e ne nasce uno **nuovo**, con nome e IP diversi. Con `-l app=flask` il watch non mostrava nulla: quella è la label ①, nessun Pod la ha. Primo debug di un selector che non matcha.

**C. Scaling dichiarativo vs imperativo**
```bash
# replicas: 5 nel file
kubectl apply -f lab/03-deployment/deployment.yaml     # +2 Pod, stesso ReplicaSet
kubectl scale deployment flask-deploy -n lab --replicas=2
kubectl apply -f lab/03-deployment/deployment.yaml     # torna a 5
```
`replicas` è scritto nel manifest, quindi `apply` lo considera suo e lo riporta al valore del file (diverso dalla label manuale del modulo 02).

**D. Pod orfano**
```bash
kubectl label pod <pod> -n lab app-
kubectl get pods -n lab -L app
```
Il Pod senza label resta vivo ma non matcha più il selector: il ReplicaSet lo abbandona (`ownerReferences` vuoto) e ne crea un altro.

**E. Rolling update**
```bash
kubectl get rs -n lab -w                                   # terminale 1
# image ...:v2 e nuovo change-cause nel file
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl rollout status deployment/flask-deploy -n lab
kubectl rollout history deployment/flask-deploy -n lab
kubectl port-forward deployment/flask-deploy -n lab 8080:5000
```
Con `maxSurge: 1` e `maxUnavailable: 0`: crea un Pod nuovo, aspetta che sia disponibile, spegne uno vecchio. Mai sotto 3. `apply` senza modifiche non fa nulla; con `:latest` ripubblicato il template non cambia e l'update non parte (servirebbe `kubectl rollout restart`): motivo dei tag Git.

**F. Rollback**
```bash
kubectl rollout undo deployment/flask-deploy -n lab
kubectl rollout undo deployment/flask-deploy -n lab --to-revision=1
```
Riattiva il vecchio ReplicaSet. È **imperativo**: il cluster gira con `v1` ma il repo dice `v2` → drift. In emergenza `undo` (o `helm rollback`), poi `git revert` per riallineare Git.

**G. Rompere**
- **Immagine inesistente**: rollout bloccato, 3 Pod vecchi `Running` + 1 nuovo in `ImagePullBackOff`. L'app continua a rispondere grazie a `maxUnavailable: 0`. Dopo `progressDeadlineSeconds` (600s): `ProgressDeadlineExceeded`.
- **Selector diverso dalle label del template**: l'API rifiuta il manifest.
- **Cambio del selector** su un Deployment esistente: *field is immutable*.


---

## 04 - Service

### Logica

Un Pod che muore viene ricreato con **nome e IP nuovi**: nessun client può inseguirli. Il **Service** offre un indirizzo stabile:

```
client ──▶ Service flask-svc (ClusterIP fisso + nome DNS)
                 │ selector: app=flask-hello
                 ▼
           EndpointSlice: IP:porta dei Pod selezionati, con stato ready/non ready
                 │ kube-proxy (regole iptables sul nodo)
                 ▼
           uno dei Pod pronti, scelto a caso
```

- Il Service **non è collegato al Deployment**: trova i Pod tramite il selector sulle loro label (le label del template).
- **EndpointSlice**: lista dei Pod selezionati, aggiornata dal control plane quando i Pod nascono o muoiono. Contiene anche i Pod **non pronti**, marcati con `ready: false` (e quelli in chiusura con `terminating: true`); kube-proxy manda traffico solo ai `ready: true`.
- Il **ClusterIP è virtuale**: esiste solo nelle regole iptables, nessuna interfaccia lo possiede. Per questo il `ping` non risponde.
- **DNS**: CoreDNS registra `<service>.<namespace>.svc.cluster.local`.

| Tipo | Raggiungibile da | Note |
|---|---|---|
| `ClusterIP` (default) | solo dentro il cluster | base degli altri tipi |
| `NodePort` | `IP-nodo:30000-32767` | include un ClusterIP |
| `LoadBalancer` | IP esterno dal cloud | su minikube serve `minikube tunnel` |

Le tre porte: `port` = porta del Service (usata dal client); `targetPort` = porta del container (5000); `nodePort` = porta aperta sul nodo.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: flask-svc
  namespace: lab
spec:
  type: ClusterIP
  selector:
    app: flask-hello          # label dei Pod, non del Deployment
  ports:
    - name: http
      port: 80
      targetPort: 5000
```

### Passaggi

**A. Creazione ed endpoint**
```bash
kubectl apply -f lab/04-service/service-clusterip.yaml
kubectl get svc -n lab                       # CLUSTER-IP 10.96.x.x (range diverso dai Pod 10.244.x.x)
kubectl describe svc flask-svc -n lab        # riga Endpoints: solo i Pod pronti
kubectl get pods -n lab -l app=flask-hello -o wide   # gli IP devono coincidere
kubectl get endpointslices -n lab -l kubernetes.io/service-name=flask-svc
```
Confrontare endpoint e IP dei Pod è il primo controllo quando un Service non risponde. `kubectl get endpoints` (vecchio oggetto) è deprecato.

**B. DNS interno**
```bash
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc
kubectl run sonda --rm -it --image=curlimages/curl --restart=Never -- curl -s --max-time 3 flask-svc   # da default: fallisce
kubectl run sonda --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc.lab            # funziona
kubectl exec -n lab deploy/flask-deploy -- cat /etc/resolv.conf
kubectl run dns -n lab --rm -it --image=busybox:1.36 --restart=Never -- nslookup flask-svc
```
`resolv.conf` contiene `nameserver 10.96.0.10` (il Service di CoreDNS) e la riga `search lab.svc.cluster.local svc.cluster.local cluster.local`: i suffissi che il resolver prova da solo. Per questo il nome corto funziona solo nello stesso namespace. `nslookup` restituisce il ClusterIP, non l'IP di un Pod.

**C. Load balancing**
```bash
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- \
  sh -c 'for i in $(seq 1 12); do curl -s flask-svc; echo; done'
kubectl logs -n lab -l app=flask-hello --prefix --since=1m --tail=-1
```
`--prefix` mostra quale Pod ha scritto la riga. Le richieste si distribuiscono **a caso** tra i Pod. Attenzione: con `-l` il default di `kubectl logs` è `--tail=10` per Pod, quindi senza `--tail=-1` alcune righe vengono tagliate.

**D. Gli endpoint cambiano, il Service no**
```bash
kubectl get endpointslices -n lab -l kubernetes.io/service-name=flask-svc -w   # terminale 1
kubectl delete pod -n lab -l app=flask-hello --wait=false
kubectl get svc flask-svc -n lab     # stesso CLUSTER-IP
```

**E. Sotto il cofano**
```bash
minikube ssh -- sudo iptables -t nat -L KUBE-SERVICES -n | grep flask
minikube ssh -- sudo iptables -t nat -L KUBE-SVC-<suffisso> -n    # una regola per Pod, "statistic mode random"
```
Il ping al Service non risponde: le regole riguardano TCP sulla porta 80, non ICMP.

**F. NodePort e la rete del Mac**
```bash
kubectl apply -f lab/04-service/service-nodeport.yaml   # PORT(S): 80:30080/TCP
minikube ssh -- curl -s localhost:30080                 # dal nodo: funziona
colima ssh -- curl -s 192.168.49.2:30080                # dalla VM: funziona
curl --max-time 3 192.168.49.2:30080                    # dal Mac: NON funziona
minikube service flask-nodeport -n lab --url            # tunnel → http://127.0.0.1:5xxxx
```
Perché dal Mac non funziona: la rete `192.168.49.0/24` è un bridge Docker che esiste solo nel kernel della VM Colima. Il Mac non ha una rotta verso quella rete (`netstat -rn | grep 192.168.49` è vuoto), il pacchetto va al gateway di default e si perde. L'API server è raggiungibile solo perché minikube ha **pubblicato** la porta 8443 su `127.0.0.1:32771` alla creazione del container (`docker port minikube`); il NodePort 30080 è nato dopo e non è pubblicato. Su un cluster reale i nodi hanno IP instradabili e `curl <IP-nodo>:30080` funziona (firewall permettendo); anche su Linux con driver docker funziona, perché il bridge sta nel kernel dell'host.

`port-forward` arriva a **un solo Pod** passando dall'API server; `minikube service` arriva al **Service**, che bilancia.

**G. Rompere**
- **Selector sulla label del Deployment** (`app: flask`): `Endpoints: <none>`, il DNS risolve ma la richiesta fallisce.
- **targetPort sbagliata** (8080): gli endpoint ci sono, ma *connection refused*. Bisogna controllare anche la porta, non solo gli IP.
- **Porte con nome**: `containerPort` con `name: http` nel Deployment e `targetPort: http` nel Service. Se l'app cambia porta, si modifica solo il Deployment.


---

## 05 - Probe e risorse

### Logica: probe

Finora Kubernetes sapeva solo se il **processo** era vivo. Le probe sono controlli periodici eseguiti dal **kubelet** sul container:

| Probe | Domanda | Se fallisce |
|---|---|---|
| **readiness** | "puoi ricevere traffico?" | Pod `0/1`, `ready: false` nell'EndpointSlice, niente traffico dal Service. **Nessun riavvio.** |
| **liveness** | "sei sano?" | il kubelet **riavvia il container** |
| **startup** | "hai finito di avviarti?" | sospende le altre finché non passa; se non passa entro il limite, riavvio |

- Tipi di controllo: `httpGet` (200-399 = ok), `tcpSocket`, `exec` (exit code 0 = ok).
- Parametri: `initialDelaySeconds`, `periodSeconds`, `timeoutSeconds`, `failureThreshold`. Tempo per accorgersi di un problema ≈ `periodSeconds × failureThreshold`.
- Liveness e readiness sono **indipendenti**.
- Un rolling update va avanti solo quando i Pod nuovi sono **ready**: senza readiness probe un Pod è "pronto" appena il processo parte.
- Regole pratiche: la liveness controlla solo il processo, **mai dipendenze esterne** (se cade il database non vuoi riavviare tutto), e con tempi generosi.

### Logica: risorse

| | Chi la usa | Effetto |
|---|---|---|
| **requests** | lo **scheduler** | il Pod va solo su un nodo con abbastanza risorse *non ancora richieste* |
| **limits** | il **kernel** del nodo (cgroups) | CPU oltre il limite → **throttling**; memoria oltre il limite → **OOMKilled** (exit 137) |

- La CPU è *comprimibile* (rallenta), la memoria no (uccide).
- Unità: `500m` = mezzo core; `128Mi` = 128 mebibyte.
- **Lo scheduler ragiona sulle requests, non sul consumo reale.**
- **Classi QoS** (ordine di sfratto quando il nodo è senza memoria): **BestEffort** (niente requests/limits, sfrattato per primo) → **Burstable** (requests diverse dai limits) → **Guaranteed** (requests = limits per CPU e memoria, sfrattato per ultimo).
- Dimensionamento (certificazione): request ≈ consumo misurato sotto carico tipico nei performance test; limit = margine per i picchi. Pratica diffusa: memoria request = limit; limit di CPU usato con cautela, perché genera throttling.

```yaml
          resources:
            requests:
              cpu: 50m
              memory: 64Mi
            limits:
              cpu: 200m
              memory: 128Mi
          startupProbe:
            httpGet: { path: /, port: 5000 }
            periodSeconds: 2
            failureThreshold: 30          # fino a 60s per avviarsi
          livenessProbe:
            httpGet: { path: /, port: 5000 }
            periodSeconds: 10
            failureThreshold: 3           # ~30s → restart
          readinessProbe:
            exec:
              command: ["sh", "-c", "test ! -f /tmp/notready"]   # solo per il lab: in un'app reale /ready
            periodSeconds: 3
            failureThreshold: 2
```

### Passaggi

**A. Situazione di partenza**
```bash
kubectl get pods -n lab -l app=flask-hello -o custom-columns=NAME:.metadata.name,QOS:.status.qosClass   # BestEffort
kubectl describe node minikube | grep -A12 "Allocated resources"   # requests già assegnate (~850m CPU di sistema)
minikube addons enable metrics-server
kubectl top nodes
kubectl top pods -n lab        # consumo reale
```
requests/limits sono quello che dichiari, `top` è quello che succede davvero.

**B. Probe e risorse nel Deployment**
```bash
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl rollout status deployment/flask-deploy -n lab
kubectl get pods -n lab -l app=flask-hello -w     # i Pod nuovi restano 0/1 finché startup e readiness non passano
kubectl describe pod -n lab -l app=flask-hello | grep -E "Liveness|Readiness|Startup|Limits|Requests" -A2
```
Il template cambia, quindi parte un rolling update. La QoS diventa **Burstable**.

**C. Readiness: fuori dal traffico, ma vivo**
```bash
kubectl exec -n lab <pod> -- touch /tmp/notready
kubectl get pods -n lab -l app=flask-hello        # 0/1, Running, RESTARTS invariato
kubectl describe svc flask-svc -n lab             # l'IP non è più nella riga Endpoints
kubectl get endpointslices -n lab -l kubernetes.io/service-name=flask-svc \
  -o jsonpath='{range .items[*].endpoints[*]}{.addresses[0]}{"  ready="}{.conditions.ready}{"\n"}{end}'
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- \
  sh -c 'for i in $(seq 1 12); do curl -s flask-svc; echo; done'
kubectl logs -n lab -l app=flask-hello --prefix --since=1m --tail=-1 | grep "GET /"
kubectl exec -n lab <pod> -- rm /tmp/notready     # rientra
```
Nell'EndpointSlice il Pod **resta** con `ready: false` (la colonna `ENDPOINTS` di `kubectl get` non distingue); `describe svc` mostra solo i pronti.

Come leggere i log:
- righe da **`10.244.0.1`**, ogni 10 secondi su tutti i Pod: la **liveness**, eseguita dal kubelet (IP del nodo), che non passa dal Service. Il Pod non pronto risponde `200`: l'app funziona, la liveness passa, nessun riavvio.
- righe dall'**IP del Pod `sonda`** (es. `10.244.0.101`), tutte nello stesso secondo: le richieste passate dal **Service**, arrivate solo ai Pod pronti.

**D. Liveness: probe scritta male**
`path: /healthz` (route inesistente) → `Liveness probe failed: HTTP probe failed with statuscode: 404` → riavvio ogni ~30s → `CrashLoopBackOff`. L'app funziona benissimo, ma la probe la fa riavviare in continuazione.

**E. Requests e scheduling**
`requests.cpu: 1500m` (limit `2`) → il Pod nuovo resta `Pending` con `FailedScheduling ... Insufficient cpu`, anche se `kubectl top nodes` mostra il nodo quasi inattivo.
Si vedono **4 Pod**: 3 vecchi attivi + 1 nuovo in `Pending`.
- `maxSurge: 1` → al massimo un Pod in più (3 + 1), quindi un solo Pod nuovo;
- `maxUnavailable: 0` → nessun Pod vecchio spento finché il nuovo non è disponibile.

Il rollout resta fermo senza interrompere il servizio. Requests gonfiate sprecano capacità del cluster.

**F. Memoria: OOMKilled**
```yaml
      image: polinux/stress
      args: ["--vm", "1", "--vm-bytes", "200M", "--vm-hang", "1"]
      resources:
        limits:
          memory: 100Mi
```
`OOMKilled` → `CrashLoopBackOff`, `Exit Code: 137`. I log non dicono nulla: il processo è stato ucciso dal kernel. Se un'app muore senza log, controllare `Last State`.

**G. CPU: throttling**
```yaml
      args: ["--cpu", "2"]
      resources:
        limits:
          cpu: 200m
```
`kubectl top` si ferma a ~`200m`, il Pod resta `Running` senza riavvii. In un'app reale si vede come latenza alta con il Pod "sano": in un performance test, CPU piatta sul valore del limit = throttling.

**H. QoS Guaranteed**
requests = limits (es. `100m` / `128Mi` per entrambi) → `qosClass: Guaranteed`.


---

## Comandi di diagnosi ricorrenti

| Sintomo | Comandi | Cosa cercare |
|---|---|---|
| "il Pod è sparito" | `kubectl get pods -A` | namespace sbagliato |
| `Pending` | `kubectl describe pod` | nessun evento (scheduler) o `FailedScheduling` (risorse) |
| `ImagePullBackOff` | `kubectl describe pod` | tag/immagine inesistente |
| `CrashLoopBackOff` | `describe` (Last State) + `logs --previous` | exit code, errore all'avvio, `OOMKilled` |
| restart continui con app sana | `describe pod` (eventi) | liveness probe sbagliata |
| `0/1 Running` | `describe pod` | readiness probe che fallisce |
| Service non risponde | `describe svc`, `get pods --show-labels`, EndpointSlice | `Endpoints: <none>` (selector), porta sbagliata (`targetPort`) |
| watch o selector vuoto | `--show-labels` | label del Deployment usata al posto di quella dei Pod |

---

## 06 - ConfigMap e Secret

### Prerequisito: l'app deve leggere la configurazione

Kubernetes può **fornire** la configurazione (variabili d'ambiente o file), ma è l'**applicazione** che deve leggerla. `app.py` aveva `"hello world"` scritto nel codice, quindi è servita **una sola rebuild** per insegnargli a leggere la configurazione dall'esterno. Da lì in poi, cambiare il messaggio è solo configurazione: la stessa immagine gira con valori diversi (come un'app che passa da Collaudo a Produzione).

```python
import os
from flask import Flask

app = Flask(__name__)

@app.route("/")
def hello():
    return os.environ.get("MESSAGE", "hello world")   # variabile d'ambiente, con default

@app.route("/config")
def config():
    try:
        with open("/etc/flask/message.txt") as f:      # file riletto a ogni richiesta
            return f.read()
    except FileNotFoundError:
        return "nessun file di configurazione"

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
```
Immagine pubblicata come `valeriomecocci/flask-app:v3` (tag Git + pipeline, oppure `docker build` / `docker push` a mano) e impostata nel Deployment.

### Logica

- **ConfigMap**: configurazione **non sensibile**, coppie chiave/valore. Il valore può essere una parola o un intero file.
- **Secret**: stesso meccanismo, per dati **sensibili** (password, token, certificati).
- Niente `spec`: i dati stanno in `data` (non c'è uno stato da riconciliare). Max 1 MiB. Devono stare nello **stesso namespace** del Pod.

| Uso nel Pod | Come appare nel container | Si aggiorna se cambi la ConfigMap? |
|---|---|---|
| variabile d'ambiente (`env`, `envFrom`) | `$MESSAGE` | **no**: fissata all'avvio del container |
| volume | un file per chiave, es. `/etc/flask/message.txt` | **sì**, entro ~1 minuto (sync del kubelet); non con `subPath` |
| argomenti del comando | `$(VAR)` in `command`/`args` | no |

**Chi legge cosa.** Il Service non sa nulla della configurazione: inoltra solo la connessione TCP a un Pod.
```
ConfigMap ──(kubelet, all'avvio)──▶ variabile MESSAGE nel container
curl flask-svc ──▶ Service ──▶ Pod :5000 ──▶ Flask, route "/": os.environ.get("MESSAGE")
                                          ──▶ risposta "ciao dalla ConfigMap"
```

**Perché un Secret non è cifrato.**
- I valori sono in **base64**: una *codifica* (per trasportare anche dati binari in un campo di testo), non una cifratura. Si decodifica con un comando.
- Di default i Secret sono salvati **in chiaro in etcd**.
- Quello che li protegge davvero: **RBAC** (chi può fare `get secret` o `exec` li vede), **cifratura a riposo** di etcd (da configurare), montaggio su **tmpfs** (in memoria), e **non metterli in Git** (Sealed Secrets, External Secrets, Vault).
- La differenza con la ConfigMap è di intenzione e trattamento (permessi separati, `describe` che nasconde i valori, tmpfs), non di cifratura.

**Cambiare una ConfigMap non fa partire un rolling update**: il template del Deployment non cambia. Soluzioni:
- `kubectl rollout restart` (manuale);
- annotation **`checksum/config`** nel template (pattern Helm): se la ConfigMap cambia, cambia l'hash → cambia il template → rolling update automatico;
- ConfigMap con **nome versionato** e `immutable: true`.

### Manifest

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: flask-config
  namespace: lab
data:
  MESSAGE: "ciao dalla ConfigMap"      # pensata come variabile d'ambiente
  message.txt: |                       # pensata come file
    messaggio letto da un file montato
---
apiVersion: v1
kind: Secret
metadata:
  name: flask-secret
  namespace: lab
type: Opaque
stringData:                            # in chiaro: Kubernetes lo salva in data, in base64
  DB_PASSWORD: "S3greta!"
```
`secret.yaml` con password reali **non va committato**.

Aggiunte al Deployment:
```yaml
    spec:
      volumes:
        - name: config-vol
          configMap:
            name: flask-config
            items:                       # solo alcune chiavi (senza: un file per ogni chiave)
              - key: message.txt
                path: message.txt
        - name: secret-vol
          secret:
            secretName: flask-secret     # secretName, non name
      containers:
        - name: flask-container
          image: valeriomecocci/flask-app:v3
          env:
            - name: MESSAGE
              valueFrom:
                configMapKeyRef:
                  name: flask-config
                  key: MESSAGE
            - name: DB_PASSWORD
              valueFrom:
                secretKeyRef:
                  name: flask-secret
                  key: DB_PASSWORD
          volumeMounts:
            - name: config-vol
              mountPath: /etc/flask
              readOnly: true
            - name: secret-vol
              mountPath: /etc/flask-secret
              readOnly: true
```

### Passaggi

**Prerequisito. Verifica dell'immagine v3**
```bash
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- \
  sh -c 'curl -s flask-svc; echo; curl -s flask-svc/config; echo'
```
Senza configurazione: `hello world` (default) e `nessun file di configurazione`.

**A. Creare la ConfigMap**
```bash
kubectl apply -f lab/06-configmap-secret/configmap.yaml
kubectl get configmap -n lab                         # colonna DATA = numero di chiavi
kubectl describe configmap flask-config -n lab       # valori in chiaro
kubectl get configmap flask-config -n lab -o yaml    # data al posto di spec
```
`kube-root-ca.crt` è creata da Kubernetes in ogni namespace: il certificato della CA del cluster, che serve ai Pod per fidarsi dell'API server.

**B. ConfigMap come variabile d'ambiente**
```bash
kubectl apply -f lab/03-deployment/deployment.yaml   # env nel template → rolling update
kubectl rollout status deployment/flask-deploy -n lab
kubectl exec -n lab deploy/flask-deploy -- printenv MESSAGE
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc
```
Stessa immagine `v3`, risposta `ciao dalla ConfigMap`.

**C. Cambiare la ConfigMap: le variabili non si aggiornano**
```bash
# MESSAGE: "ciao, versione 2"
kubectl apply -f lab/06-configmap-secret/configmap.yaml
kubectl exec -n lab deploy/flask-deploy -- printenv MESSAGE     # ancora il vecchio valore
kubectl rollout restart deployment/flask-deploy -n lab          # riavvio controllato
kubectl rollout status deployment/flask-deploy -n lab
```
Le variabili sono lette solo all'avvio del container, e il Deployment non sa che la ConfigMap è cambiata (template identico). `rollout restart` aggiunge l'annotation `kubectl.kubernetes.io/restartedAt` al template e fa partire un rolling update. Una pipeline che fa solo `apply` o `helm upgrade` non lo farebbe: da qui il pattern `checksum/config`.

**D. ConfigMap come volume: aggiornamento senza riavvio**
```bash
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl exec -n lab deploy/flask-deploy -- ls -la /etc/flask
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc/config
# cambiare message.txt nella ConfigMap, poi:
kubectl apply -f lab/06-configmap-secret/configmap.yaml
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- \
  sh -c 'for i in $(seq 1 20); do curl -s flask-svc/config; sleep 5; done'
```
- `message.txt -> ..data/message.txt` e `..data -> ..<timestamp>`: link simbolici. Il kubelet prepara una nuova cartella e sposta il link `..data` in un colpo solo: aggiornamento **atomico**, l'app non legge mai un file a metà.
- Entro ~1 minuto `/config` cambia, con `RESTARTS` a 0 e Pod con lo stesso nome.
- Funziona perché l'app rilegge il file a ogni richiesta: un'app che legge la configurazione solo all'avvio non se ne accorgerebbe.
- Stessa ConfigMap, comportamento diverso tra C e D solo per il modo in cui viene usata. Con `subPath` il file non si aggiorna.

**E. `envFrom`: tutte le chiavi come variabili**
```yaml
          envFrom:
            - configMapRef:
                name: flask-config
              prefix: CFG_
```
```bash
kubectl exec -n lab deploy/flask-deploy -- printenv | grep CFG_
```
Compare `CFG_MESSAGE`; `message.txt` viene scartata (il punto non è valido in un nome di variabile). Convenzione: `MAIUSCOLO_CON_UNDERSCORE` per le chiavi-variabile, nome di file per le chiavi-file.

**F. Secret: base64 non è cifratura**
```bash
kubectl apply -f lab/06-configmap-secret/secret.yaml
kubectl describe secret flask-secret -n lab          # DB_PASSWORD: 8 bytes (valore nascosto)
kubectl get secret flask-secret -n lab -o yaml       # data: DB_PASSWORD: UzNncmV0YSE= (stringData sparito)
kubectl get secret flask-secret -n lab -o jsonpath='{.data.DB_PASSWORD}' | base64 -d; echo   # S3greta!
kubectl create secret generic prova --from-literal=TOKEN=abc123 -n lab --dry-run=client -o yaml  # genera il manifest
```
Uso nel Pod:
```bash
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl exec -n lab deploy/flask-deploy -- printenv DB_PASSWORD
kubectl exec -n lab deploy/flask-deploy -- cat /etc/flask-secret/DB_PASSWORD; echo
kubectl exec -n lab deploy/flask-deploy -- sh -c 'mount | grep flask-secret'   # tmpfs: in memoria
```
Nel container il valore è già decodificato. Chi può fare `exec` vede la password (permessi → modulo 10). Mai esporre un Secret via HTTP.

Extra, il Secret in chiaro in etcd:
```bash
kubectl get pod etcd-minikube -n kube-system -o yaml | grep -E "cert-file|key-file|trusted-ca-file"
kubectl exec -n kube-system etcd-minikube -- etcdctl \
  --endpoints=https://127.0.0.1:2379 \
  --cacert=/var/lib/minikube/certs/etcd/ca.crt \
  --cert=/var/lib/minikube/certs/etcd/server.crt \
  --key=/var/lib/minikube/certs/etcd/server.key \
  get /registry/secrets/lab/flask-secret | grep -a S3greta
```
Le chiavi in etcd seguono lo schema `/registry/<tipo>/<namespace>/<nome>`. Senza cifratura a riposo la password è leggibile nel database.

**G. Rompere**
- **ConfigMap inesistente** (`name: flask-config-sbagliata`) → Pod in **`CreateContainerConfigError`**, evento `configmap ... not found`. I Pod vecchi restano su (`maxUnavailable: 0`). Per configurazione facoltativa: `optional: true`.
- **Chiave inesistente** (`key: MESSAGGIO`) → `couldn't find key MESSAGGIO in ConfigMap lab/flask-config`.
- **Valore in chiaro in `data`**:
  - `password: S3greta!` → *illegal base64 data* (`!` non è base64);
  - `password: mySecretPassword` → **accettato** (per caso è base64 valido) ma decodifica in byte senza senso:
    ```bash
    kubectl get secret broken -n lab -o jsonpath='{.data.password}' | base64 -d | xxd | head -2
    ```
  Regola: `data` = valori già in base64, `stringData` = valori in chiaro.



- Le credenziali Docker Hub della pipeline stanno nelle Credentials di Jenkins, non nel Jenkinsfile: stesso principio di un Secret fuori da Git.
- Con un registry privato il cluster userebbe un Secret `kubernetes.io/dockerconfigjson` referenziato con `imagePullSecrets`; senza, `ErrImagePull` per autenticazione.

Da aggiungere alla tabella di diagnosi:

| Sintomo | Comandi | Cosa cercare |
|---|---|---|
| `CreateContainerConfigError` | `kubectl describe pod` | ConfigMap/Secret o chiave inesistente, namespace diverso |
| valore di configurazione non aggiornato | `printenv` nel container | variabile d'ambiente: serve un riavvio (`rollout restart` o `checksum/config`) |


## 07 - Ingress

### Logica

**Il limite dei Service.** Con NodePort o LoadBalancer serve un'esposizione **per ogni Service**: 20 microservizi = 20 porte o 20 load balancer. Il Service lavora a **livello 4** (TCP): instrada per IP e porta, non sa nulla di HTTP.

**L'Ingress** lavora a **livello 7** (HTTP): con **un solo punto di ingresso** smista le richieste verso Service diversi in base a:
- **host** richiesto (`flask.local` → un Service, `echo.local` → un altro);
- **path** (`/` → un Service, `/echo` → un altro).

Può anche **terminare il TLS** (gestire HTTPS al posto delle app).

**Due pezzi distinti:**

| | Cos'è | Chi lo fornisce |
|---|---|---|
| **Ingress** (risorsa) | oggetto YAML con le **regole**: "host X, path Y → Service Z" | lo scriviamo noi |
| **Ingress controller** | **reverse proxy** vero (nginx, HAProxy, Traefik...) in un Pod: osserva le risorse Ingress e si riconfigura da solo | va **installato** (su minikube: addon `ingress` = ingress-nginx) |

- **Senza controller, una risorsa Ingress non fa nulla**: viene salvata in etcd ma nessuno la legge. Stesso schema di sempre: l'oggetto dichiara lo stato desiderato, un controller lo realizza.
- **IngressClass**: la risorsa dichiara `ingressClassName: nginx`, e solo il controller di quella classe la prende in carico.
- ingress-nginx usa il Service per **trovare i Pod** (EndpointSlice) e manda il traffico **direttamente ai loro IP**, solo a quelli `ready`.
- **OpenShift**: le **Route** sono l'equivalente dell'Ingress; il router di OpenShift è un HAProxy che fa da ingress controller.
- ingress-nginx è stato messo in dismissione dalla community Kubernetes; il successore è la **Gateway API**. I concetti (regole, controller, TLS) restano gli stessi.

### Schema generale (come nel libro di Poulton)



```text
                 Internet / client
                        │
              ┌─────────▼──────────┐
              │ Cloud load balancer│   un solo IP pubblico
              └─────────┬──────────┘
                        │
        ┌───────────────▼────────────────┐
        │       Ingress controller        │   Pod nginx/HAProxy nel cluster
        │  ┌──────────────────────────┐   │
        │  │ Ingress rules            │   │   lette dalle risorse Ingress
        │  │  host a.com  → svc-a     │   │
        │  │  host b.com  → svc-b     │   │
        │  └──────────────────────────┘   │
        └───────┬─────────────────┬───────┘
                │                 │
          ┌─────▼─────┐     ┌─────▼─────┐
          │ Service A │     │ Service B │
          └─┬───┬───┬─┘     └─┬───┬───┬─┘
            │   │   │         │   │   │
           Pod Pod Pod       Pod Pod Pod
```



### Schema del nostro laboratorio

```
 Mac
  │  browser / curl  http(s)://flask.local  ·  http://echo.local
  │  /etc/hosts: flask.local, echo.local → 127.0.0.1
  ▼
 127.0.0.1:80/443  ── minikube tunnel ──┐       (alternativa: kubectl port-forward
                                        │        svc/ingress-nginx-controller 8080:80
                                        │        + curl -H "Host: flask.local")
 ┌─ cluster minikube ───────────────────▼───────────────────────────────┐
 │                                                                      │
 │  namespace ingress-nginx                                             │
 │  Service ingress-nginx-controller ─▶ Pod ingress-nginx-controller    │
 │                                       (nginx + TLS con Secret flask-tls)
 │        ┌─────────────────────────────────────────────────────┐      │
 │        │ Ingress flask-ingress (namespace lab)               │      │
 │        │   flask.local  /echo → echo-svc:80                  │      │
 │        │   flask.local  /     → flask-svc:80  (anche /config)│      │
 │        │   echo.local   /     → echo-svc:80                  │      │
 │        └──────────┬───────────────────────────┬──────────────┘      │
 │                   │ IP dei Pod dall'          │                     │
 │                   │ EndpointSlice (solo ready)│                     │
 │  namespace lab    ▼                           ▼                     │
 │        ┌──────────────────┐         ┌──────────────────┐            │
 │        │ Service flask-svc│         │ Service echo-svc │            │
 │        │ 80 → 5000        │         │ 80 → 5678        │            │
 │        └─┬──────┬──────┬──┘         └────────┬─────────┘            │
 │          │      │      │                     │                      │
 │     Pod flask Pod flask Pod flask        Pod echo                   │
 │     (flask-deploy, app: flask-hello)    (http-echo)                 │
 └──────────────────────────────────────────────────────────────────────┘

```
Al posto del cloud load balancer, sul Mac c'è `minikube tunnel` (o un port-forward); le frecce dal controller ai Pod sono dirette: il Service serve a trovarli.

### Manifest

```yaml
apiVersion: networking.k8s.io/v1   # gruppo dedicato alla rete
kind: Ingress
metadata:
  name: flask-ingress
  namespace: lab                   # stesso namespace dei Service a cui punta
spec:
  ingressClassName: nginx          # quale controller gestisce questa risorsa
  tls:
    - hosts:
        - flask.local
      secretName: flask-tls        # Secret TLS nello stesso namespace
  rules:
    - host: flask.local            # vale solo per richieste con questo Host
      http:
        paths:
          - path: /echo
            pathType: Prefix       # /echo e tutto ciò che inizia con /echo
            backend:
              service:
                name: echo-svc
                port:
                  number: 80       # la "port" del Service, non la porta del container
          - path: /
            pathType: Prefix
            backend:
              service:
                name: flask-svc
                port:
                  number: 80
    - host: echo.local
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: echo-svc
                port:
                  number: 80
```
`pathType`: `Prefix` (il path e tutto ciò che sta sotto), `Exact` (solo quel path), `ImplementationSpecific` (decide il controller). Con più path vince il **prefisso più lungo**, l'ordine nel file non conta.

### Passaggi

**A. Installare l'ingress controller**
```bash
minikube addons enable ingress              # installa ingress-nginx
kubectl get pods -n ingress-nginx -w        # controller 1/1 Running; i Pod admission "Completed" sono Job finiti
kubectl get ingressclass                    # classe "nginx"
kubectl get deploy,svc -n ingress-nginx     # il controller è un normale Deployment con un Service
```
Con Colima a 3 GiB il controller può andare in difficoltà: meglio 4 CPU / 6 GiB.

**B. La prima risorsa Ingress** (solo `flask.local` → `flask-svc`)
```bash
kubectl apply -f lab/07-ingress/ingress.yaml
kubectl get ingress -n lab -w                    # ADDRESS si riempie = il controller l'ha presa in carico
kubectl describe ingress flask-ingress -n lab    # accanto a flask-svc:80 compaiono gli IP dei Pod
```

**C. Raggiungere l'app: l'header Host**
```bash
kubectl port-forward -n ingress-nginx svc/ingress-nginx-controller 8080:80   # terminale 1
curl -s -H "Host: flask.local" localhost:8080; echo          # messaggio dalla ConfigMap
curl -s -H "Host: flask.local" localhost:8080/config; echo   # contenuto del file montato
curl -s localhost:8080                                       # 404 di nginx: nessuna regola per "localhost"
curl -v -H "Host: flask.local" localhost:8080 2>&1 | grep -E "^> (GET|Host)"   # la richiesta inviata
```
Un solo indirizzo e una sola porta: il controller sceglie il Service leggendo l'header `Host`. Senza corrispondenza risponde il **default backend** (404). Il browser imposta `Host` da solo in base all'URL.

Con il nome vero:
```bash
echo "127.0.0.1 flask.local" | sudo tee -a /etc/hosts   # rubrica locale consultata prima del DNS
minikube tunnel                                          # espone il controller su 127.0.0.1:80/443 (chiede sudo)
curl http://flask.local                                  # oppure nel browser
```

**D. Instradamento per path** (seconda app `hashicorp/http-echo`, Deployment `echo` + Service `echo-svc` 80 → 5678)
```bash
kubectl apply -f lab/07-ingress/echo.yaml
kubectl apply -f lab/07-ingress/ingress.yaml   # aggiunto il path /echo
curl -s http://flask.local/; echo              # Flask
curl -s http://flask.local/config; echo        # Flask (sotto il prefisso /)
curl -s http://flask.local/echo; echo          # echo: prefisso più lungo
```

**E. Instradamento per host**
```bash
echo "127.0.0.1 echo.local" | sudo tee -a /etc/hosts
kubectl apply -f lab/07-ingress/ingress.yaml   # aggiunta la regola echo.local
curl -s http://echo.local; echo
curl -s http://flask.local; echo
```
Stesso IP, stessa porta, due app diverse: come i *virtual host* di un web server.

**F. Dentro il controller**
```bash
kubectl exec -n ingress-nginx deploy/ingress-nginx-controller -- \
  cat /etc/nginx/nginx.conf | grep -A3 "server_name flask.local"     # config nginx generata dalle regole
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=5   # log di accesso: backend e IP:porta del Pod
```
Readiness rispettata anche dal controller:
```bash
kubectl exec -n lab <pod-flask> -- touch /tmp/notready
for i in $(seq 1 10); do curl -s -o /dev/null http://flask.local; done
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=10 \
  | grep -o "10\.244\.[0-9.]*:5000" | sort | uniq -c   # solo i Pod pronti
kubectl exec -n lab <pod-flask> -- rm /tmp/notready
```

**G. HTTPS: TLS sull'Ingress**

Come funziona:
```
 client ──HTTPS (cifrato)──▶ ingress controller ──HTTP semplice──▶ Pod flask :5000
              ▲                      │
              │                      │ legge tls.crt e tls.key
     verifica il certificato         ▼
     (è davvero flask.local?)   Secret flask-tls (namespace lab)
```
- Il **TLS termina al controller** (*TLS termination*): il client parla HTTPS con nginx, nginx parla HTTP con i Pod. Flask non sa nulla di HTTPS.
- Il Secret di tipo `kubernetes.io/tls` contiene due chiavi standard:
  - **`tls.crt`** (certificato): il controller lo **presenta al client** per dimostrare di essere `flask.local`. Contiene il nome (SAN) e la chiave pubblica.
  - **`tls.key`** (chiave privata): il controller la usa per **stabilire la connessione cifrata** con il client durante l'handshake TLS. Non lascia mai il server: chi la possiede può spacciarsi per `flask.local`.
  - **Secret `flask-tls`**: è solo il **contenitore** da cui il controller li legge.
- Nell'Ingress, il blocco `tls` dice: "per l'host `flask.local` usa il certificato del Secret `flask-tls`". Il Secret deve stare **nello stesso namespace** dell'Ingress.
- Con un certificato auto-firmato nessuna CA garantisce l'identità: il client si lamenta (con curl serve `-k`). In produzione il certificato è firmato da una CA (aziendale, o pubblica come Let's Encrypt, spesso tramite cert-manager).

Generare il certificato:
```bash
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout /tmp/flask.key -out /tmp/flask.crt -subj "/CN=flask.local" \
  -addext "subjectAltName=DNS:flask.local"
```
- `-x509`: certificato auto-firmato (non una richiesta per una CA);
- `-nodes`: chiave privata senza password;
- `-newkey rsa:2048`: genera una nuova chiave RSA a 2048 bit;
- `-subj` / `-addext`: il certificato vale per `flask.local` (i client controllano il SAN).

File in `/tmp` di proposito: **la chiave privata non va nel repo**.

Creare il Secret (imperativo per scelta: il materiale segreto non finisce nel manifest versionato):
```bash
kubectl create secret tls flask-tls -n lab --cert=/tmp/flask.crt --key=/tmp/flask.key
kubectl get secret flask-tls -n lab        # TYPE kubernetes.io/tls, DATA 2 (tls.crt, tls.key)
```

Aggiungere il blocco `tls` all'Ingress e verificare:
```bash
kubectl apply -f lab/07-ingress/ingress.yaml
curl -sk https://flask.local; echo                                  # -k: accetta il certificato auto-firmato
curl -vk https://flask.local 2>&1 | grep -E "subject:|issuer:"       # CN=flask.local, emesso da sé stesso
curl -sI http://flask.local | head -3                               # 308 Permanent Redirect verso HTTPS
```
Con il TLS configurato, ingress-nginx reindirizza da solo HTTP su HTTPS.

**H. Rompere**
- **`ingressClassName: traefik`** → `ADDRESS` vuoto, la richiesta riceve 404: nessun controller gestisce la risorsa.
  ```bash
  curl -s -o /dev/null -w "%{http_code}\n" http://flask.local   # stampa solo il codice HTTP
  ```
- **Service inesistente nel backend** → **`503 Service Temporarily Unavailable`**: la regola c'è, ma dietro non c'è nessuno. Stesso risultato con `Endpoints: <none>` (selector sbagliato, Pod tutti non pronti).
- **Path che l'app non conosce** (`/app` → Flask) → **404 di Flask**, non di nginx: l'Ingress inoltra il path così com'è.
  ```bash
  curl -sI http://flask.local/app | grep -i server   # Werkzeug = Flask, nginx = controller
  ```
  Soluzione: riscrittura del path con annotation specifica di ingress-nginx.
  ```yaml
  metadata:
    annotations:
      nginx.ingress.kubernetes.io/rewrite-target: /$2
  ...
            - path: /app(/|$)(.*)
              pathType: ImplementationSpecific
  ```
  `/app` → `/`, `/app/config` → `/config`. Le annotation `nginx.ingress.kubernetes.io/*` valgono solo per ingress-nginx (limite risolto dalla Gateway API).


**Pulizia**
```bash
kubectl delete -f lab/07-ingress/echo.yaml   # e togliere echo.local e /echo dall'Ingress
sudo nano /etc/hosts                          # rimuovere le righe aggiunte quando non servono più
```

Da aggiungere alla tabella di diagnosi:

| Sintomo | Comandi | Cosa cercare |
|---|---|---|
| Ingress con `ADDRESS` vuoto | `kubectl get ingress`, `kubectl get ingressclass` | controller assente o `ingressClassName` sbagliata |
| `404` dall'Ingress | `curl -sI ... \| grep -i server` | `nginx` = nessuna regola per host/path; `Werkzeug` = path non gestito dall'app (rewrite) |
| `503` dall'Ingress | `describe ingress`, `describe svc` | Service inesistente o senza endpoint pronti |




## 08 - Storage

### Logica

**Il problema.** Il filesystem di un container è usa e getta: quando il container viene ricreato, tutto quello che ha scritto sparisce. Per un'app stateless (come la Flask) va bene, per un database no.

Un **volume** è una cartella montata nel container: si dichiara a livello di Pod (`spec.volumes`) e si collega ai container (`volumeMounts`). La differenza tra i tipi è **quanto vive il dato**:

| Famiglia | Esempi | Vita del dato |
|---|---|---|
| **effimeri** | `emptyDir`, `configMap`, `secret` | quanto il **Pod** (sopravvive ai restart del container, non alla cancellazione del Pod) |
| **persistenti** | PersistentVolume (tramite PVC) | **indipendente** dal Pod: sopravvive a cancellazioni, rollout, rescheduling |

**I tre oggetti dello storage persistente:**
- **PersistentVolume (PV)**: un pezzo di storage reale (disco, cartella, share di rete). **Cluster-scoped** (niente namespace, come i Node).
- **PersistentVolumeClaim (PVC)**: una **richiesta** di storage nel namespace dell'app ("1Gi, RWO, classe standard"). Il Pod punta sempre alla PVC, mai al PV.
- **StorageClass (SC)**: lo stampo per creare PV **al volo**; indica il *provisioner* (oggi quasi sempre un driver **CSI**: EBS, Azure Disk, Ceph, NFS...).

Analogia: la PVC sta al PV come le `requests` di un Pod stanno a un Node.

```
  sviluppatore                          amministratore / cluster
 ┌───────────────────────────┐         ┌───────────────────────────────┐
 │ PVC pvc-dati-flask (lab)  │──usa──▶ │ StorageClass "standard"       │
 │ 1Gi, RWO, classe standard │         │ provisioner: minikube-hostpath│
 └─────────────┬─────────────┘         └──────────────┬────────────────┘
               │ binding 1:1                          │ crea al volo
               ▼                                      ▼
 ┌──────────────────────────────────────────────────────────────────┐
 │ PV pvc-xxxx (cluster-scoped) · 1Gi · RWO · reclaim Delete         │
 │ su minikube = cartella sul nodo:                                  │
 │ /tmp/hostpath-provisioner/lab/pvc-dati-flask                      │
 └──────────────────────────────────────────────────────────────────┘
               ▲
               │ montato da
 ┌─────────────┴─────────────────────────┐
 │ Pod: volumes.persistentVolumeClaim    │
 │        claimName: pvc-dati-flask      │
 └───────────────────────────────────────┘
```

**Provisioning:**
- **statico**: l'amministratore crea i PV in anticipo, la PVC si lega a uno compatibile;
- **dinamico**: la PVC nomina una StorageClass e il provisioner crea il PV (il caso normale).

**Access mode** (riguardano i **nodi**, non i Pod):
- `ReadWriteOnce` (RWO): lettura/scrittura da **un nodo** alla volta (più Pod sullo stesso nodo sì);
- `ReadOnlyMany` (ROX): sola lettura da molti nodi;
- `ReadWriteMany` (RWX): lettura/scrittura da molti nodi (serve storage condiviso: NFS, CephFS);
- `ReadWriteOncePod` (RWOP): **un solo Pod**.

**Reclaim policy** (cosa succede al PV quando si cancella la PVC):
- `Delete`: PV e dati cancellati (default dei PV dinamici);
- `Retain`: PV e dati restano, PV in stato `Released`, lo ripulisce un amministratore.

**volumeBindingMode** della StorageClass:
- `Immediate`: PV creato appena nasce la PVC;
- `WaitForFirstConsumer`: si aspetta il primo Pod, così il disco nasce nella zona del nodo scelto (cluster cloud multi-zona).

### Prerequisito: l'app

L'app legge il file `/etc/flask/message_file.txt` nella route `/config`. Immagine ricostruita e pubblicata su Docker Hub, impostata nel Deployment (`image: valeriomecocci/flask-app:<TAG>`, il tag con `message_file.txt`), rollout verificato.

```python
import os
from flask import Flask

app = Flask(__name__)

@app.route("/")
def hello():
    # legge la variabile d'ambiente MESSAGE; se non c'è, usa il default
    return os.environ.get("MESSAGE", "hello world v3 - config maps & secrets")

@app.route("/config")
def config():
    # legge un file a ogni richiesta: servirà per vedere gli aggiornamenti dal vivo
    try:
        with open("/etc/flask/message_file.txt") as f:
            return f.read()
    except FileNotFoundError:
        return "nessun file di configurazione"

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
    # host='0.0.0.0' accetta connessioni da qualsiasi ip
    # port=5000 porta su cui il server rimane in ascolto
```

**Il nome del file lo decide solo l'app.** Kubernetes monta una **cartella** (`/etc/flask`); cosa c'è dentro e cosa viene letto lo decide il codice. Per questo si scrive in `/etc/flask/message_file.txt`: è lì che l'app cerca.

### Passaggi

**A. Cosa offre il cluster**
```bash
kubectl get storageclass                       # "standard" (default) su minikube
kubectl describe storageclass standard         # Provisioner: k8s.io/minikube-hostpath, ReclaimPolicy: Delete, VolumeBindingMode: Immediate
kubectl get pod storage-provisioner -n kube-system   # il provisioner (il Pod con tanti restart del modulo 00)
kubectl get pv                                 # niente -n: i PV sono cluster-scoped
kubectl get pvc -A
```
Una PVC senza `storageClassName` usa la classe marcata `(default)`.

**B. emptyDir: condiviso tra container, vive quanto il Pod**

`lab/08-storage/emptydir.yaml`
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: condiviso
  namespace: lab
spec:
  volumes:
    - name: scratch
      emptyDir: {}                 # cartella vuota creata quando il Pod arriva sul nodo
  containers:
    - name: scrittore
      image: busybox:1.36
      command: ["sh", "-c", "while true; do date >> /dati/log.txt; sleep 5; done"]
      volumeMounts:
        - name: scratch
          mountPath: /dati
    - name: lettore
      image: busybox:1.36
      command: ["sh", "-c", "sleep 3600"]
      volumeMounts:
        - name: scratch
          mountPath: /letture      # stessa cartella, percorso diverso
```
```bash
kubectl apply -f lab/08-storage/emptydir.yaml
kubectl exec -n lab condiviso -c lettore -- tail -3 /letture/log.txt   # il lettore vede il file dello scrittore

# restart del container: i dati restano
minikube ssh -- docker ps --filter name=k8s_scrittore_condiviso --format '{{.ID}}'
minikube ssh -- docker kill <ID>
kubectl get pod condiviso -n lab                                        # RESTARTS 1
kubectl exec -n lab condiviso -c lettore -- head -3 /letture/log.txt   # ci sono ancora le righe vecchie

# cancellazione del Pod: i dati spariscono
kubectl delete -f lab/08-storage/emptydir.yaml
kubectl apply -f lab/08-storage/emptydir.yaml
kubectl exec -n lab condiviso -c lettore -- head -3 /letture/log.txt   # file ripartito da zero
kubectl delete -f lab/08-storage/emptydir.yaml
```
L'`emptyDir` appartiene al **Pod**, non al container: utile per condividere file tra container dello stesso Pod.

**C. Provisioning dinamico: la PVC crea il suo PV**

`lab/08-storage/pvc.yaml`
```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: pvc-dati-flask
  namespace: lab
spec:
  storageClassName: standard       # omettibile: è la classe di default
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 1Gi
```
```bash
kubectl apply -f lab/08-storage/pvc.yaml
kubectl get pvc -n lab             # Bound subito (classe Immediate); colonna VOLUME = pvc-xxxx
kubectl get pv                     # PV creato dal provisioner, CLAIM lab/pvc-dati-flask, RECLAIM Delete
kubectl describe pv $(kubectl get pvc pvc-dati-flask -n lab -o jsonpath='{.spec.volumeName}') | grep Path
minikube ssh -- ls -la <path-trovato>    # la cartella sul nodo, vuota
```
Il terzo comando prende il nome del PV dalla PVC (`.spec.volumeName`) e ne mostra il percorso: su minikube un PV è una **cartella sul nodo** (`Type: HostPath`). In un cluster vero sarebbe un disco cloud o una share di rete.

**D. I dati sopravvivono al Pod**

`lab/08-storage/writer.yaml`
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: writer
  namespace: lab
spec:
  volumes:
    - name: dati
      persistentVolumeClaim:
        claimName: pvc-dati-flask  # il Pod punta alla PVC, mai al PV
  containers:
    - name: writer
      image: busybox:1.36
      command: ["sh", "-c", "while true; do date >> /dati/log.txt; sleep 5; done"]
      volumeMounts:
        - name: dati
          mountPath: /dati
```
```bash
kubectl apply -f lab/08-storage/writer.yaml
sleep 20
kubectl exec -n lab writer -- cat /dati/log.txt
kubectl delete -f lab/08-storage/writer.yaml
kubectl apply -f lab/08-storage/writer.yaml
sleep 10
kubectl exec -n lab writer -- cat /dati/log.txt        # ci sono anche le righe di prima
minikube ssh -- cat <path-trovato>/log.txt             # lo stesso file, sul nodo
kubectl delete -f lab/08-storage/writer.yaml           # la PVC resta
```
Stesso esperimento di B, risultato opposto: la PVC vive indipendentemente dal Pod.

**E. La PVC nel Deployment flask**

Nel Deployment il volume `config-vol` di tipo `configMap` viene **sostituito** con la PVC, sullo stesso `mountPath`:
```yaml
    spec:
      volumes:
        - name: config-vol               # nome del volume
          persistentVolumeClaim:
            claimName: pvc-dati-flask    # collega il volume alla PVC
      containers:
        - name: flask-container
          ...
          volumeMounts:                  # monta i volumi creati in spec.template.spec.volumes
            - name: config-vol           # deve corrispondere al nome del volume in volumes
              mountPath: /etc/flask      # dove appare la cartella nel container
              # niente readOnly: true, perché vogliamo scriverci
```

Come si collega tutto:
```
volumes: config-vol ── claimName ──▶ PVC pvc-dati-flask ──Bound──▶ PV ──▶ cartella sul nodo
    ▲                                                                       │
    └── name ── volumeMounts: config-vol, mountPath /etc/flask ◀────────────┘
                 (la cartella del PV appare come /etc/flask nel container)

app.py: open("/etc/flask/message_file.txt")   ← il nome del file lo decide solo l'app
```
- `claimName` collega il volume alla PVC, la PVC è legata al PV, il PV è una cartella sul nodo.
- `name: config-vol` è un'etichetta interna al Pod che unisce `volumes` e `volumeMounts`.
- `mountPath: /etc/flask` fa apparire l'**intera cartella del PV** come `/etc/flask`, nascondendo quello che c'era nell'immagine.
- Su uno stesso `mountPath` si monta **un solo volume**: per questo la ConfigMap è stata sostituita, non affiancata. L'oggetto ConfigMap `flask-config` resta nel cluster, e la variabile `MESSAGE` (route `/`) continua a leggerla tramite `configMapKeyRef`.

```bash
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl rollout status deployment/flask-deploy -n lab
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc/config; echo
# → nessun file di configurazione (nel volume c'è solo log.txt)

kubectl get pods -n lab -l app=flask-hello
kubectl exec -n lab <uno-dei-pod> -- sh -c 'echo "scritto su un volume persistente" > /etc/flask/message_file.txt'
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- \
  sh -c 'for i in $(seq 1 6); do curl -s flask-svc/config; done'
# → sempre il nuovo testo, qualunque Pod risponda: i 3 Pod montano lo stesso volume

kubectl rollout restart deployment/flask-deploy -n lab
kubectl rollout status deployment/flask-deploy -n lab
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc/config
# → tre Pod nuovi, il file c'è ancora

kubectl exec -n lab deploy/flask-deploy -- ls -la /etc/flask   # file visti dal container
minikube ssh -- ls -la <path-trovato>                          # gli stessi file sul nodo
```
- Scrivendo `/etc/flask/altro_file.txt` il file viene **salvato** nel volume, ma l'app cerca `message_file.txt`: `FileNotFoundError` → `nessun file di configurazione`. Il volume funziona, è il nome che non coincide.
- **Tre Pod su un volume RWO**: funziona perché RWO vuol dire "un **nodo** alla volta" e il cluster ha un solo nodo. Con più nodi, i Pod su un altro nodo resterebbero in `ContainerCreating` con `Multi-Attach error`. Per condividere tra nodi serve RWX; per un solo Pod, RWOP.
- Un database replicato vuole **un volume per replica**, non un volume condiviso: è il compito dello StatefulSet (modulo 09).

**Ripristino della ConfigMap** dopo l'esercizio, con il nuovo nome del file in `items.path`:
```yaml
      volumes:
        - name: config-vol
          configMap:
            name: flask-config
            items:
              - key: message.txt           # chiave nella ConfigMap
                path: message_file.txt     # nome del file nel container: deve essere quello che legge l'app
      ...
          volumeMounts:
            - name: config-vol
              mountPath: /etc/flask
              readOnly: true
```
```bash
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc/config
```
Con `path: message.txt` la route `/config` risponderebbe di nuovo `nessun file di configurazione`. Lo stesso percorso `/etc/flask` può essere alimentato da una ConfigMap (configurazione versionata, sola lettura) o da un PV (dati scritti a runtime): l'app non sa da dove arriva il file.

**F. Reclaim policy: Delete e Retain**

Delete (PV dinamico):
```bash
kubectl get pv                                   # annotare il PV di pvc-dati-flask
kubectl delete -f lab/08-storage/pvc.yaml
kubectl get pv                                   # il PV è sparito
minikube ssh -- ls <path-trovato>                # anche la cartella: dati persi
```

Retain (PV statico, creato "da amministratore") - `lab/08-storage/pv-manuale.yaml`
```yaml
apiVersion: v1
kind: PersistentVolume
metadata:
  name: pv-manuale                 # niente namespace: cluster-scoped
spec:
  capacity:
    storage: 500Mi
  accessModes:
    - ReadWriteOnce
  persistentVolumeReclaimPolicy: Retain
  storageClassName: manuale        # classe senza provisioner: serve solo ad abbinare PV e PVC
  hostPath:
    path: /data/pv-manuale         # cartella sul nodo
    type: DirectoryOrCreate        # creala se non esiste
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: claim-manuale
  namespace: lab
spec:
  storageClassName: manuale        # deve corrispondere a quella del PV
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 500Mi
```
```bash
kubectl apply -f lab/08-storage/pv-manuale.yaml
kubectl get pv pv-manuale                        # Available → Bound
kubectl get pvc claim-manuale -n lab

minikube ssh -- "echo dato-importante | sudo tee /data/pv-manuale/file.txt"
kubectl delete pvc claim-manuale -n lab
kubectl get pv pv-manuale                        # Released: il PV resta
minikube ssh -- cat /data/pv-manuale/file.txt    # i dati ci sono ancora

kubectl apply -f lab/08-storage/pv-manuale.yaml
kubectl get pvc claim-manuale -n lab             # Pending
kubectl get pv pv-manuale -o jsonpath='{.spec.claimRef.name}{"\n"}'   # ricorda la vecchia PVC
```
Un PV `Released` non si concede a una nuova PVC da solo (`claimRef` punta alla vecchia): potrebbe contenere dati di altri. Lo deve liberare un amministratore.
```bash
kubectl patch pv pv-manuale --type json -p '[{"op":"remove","path":"/spec/claimRef"}]'   # toglie claimRef
kubectl get pvc claim-manuale -n lab             # Bound, con i dati vecchi ancora dentro

kubectl delete -f lab/08-storage/pv-manuale.yaml
minikube ssh -- sudo rm -rf /data/pv-manuale     # con Retain i dati vanno tolti a mano
```

**G. Rompere**
- **StorageClass inesistente** (`storageClassName: veloce`): PVC `Pending` (`storageclass ... "veloce" not found`), Pod `Pending` con `FailedScheduling ... unbound immediate PersistentVolumeClaims`. Terzo motivo di Pending dopo scheduler assente (00) e risorse insufficienti (05).
  ```bash
  kubectl describe pvc <nome> -n lab | tail -3
  kubectl describe pod <nome> -n lab | tail -3
  ```
- **Nessun PV compatibile** (classe `manuale`, PV 500Mi, PVC 2Gi): PVC `Pending` per sempre. Al contrario, PVC 100Mi su PV 500Mi: si lega e prende **tutto** il PV (binding 1:1).
- **Cancellare una PVC in uso** (ricreare `pvc-dati-flask` e il Pod `writer`):
  ```bash
  kubectl delete pvc pvc-dati-flask -n lab --wait=false
  kubectl get pvc pvc-dati-flask -n lab            # Terminating
  kubectl get pvc pvc-dati-flask -n lab -o jsonpath='{.metadata.finalizers}{"\n"}'   # kubernetes.io/pvc-protection
  kubectl delete pod writer -n lab
  kubectl get pvc -n lab                           # ora sparisce
  ```
  Il finalizer impedisce di togliere il disco sotto un Pod in esecuzione.

**H. Helm e certificazione**
```bash
kubectl get pvc -n formazione-sou
helm get values <release> -n formazione-sou --all | grep -A8 -i persistence
```
I chart con stato (database, code) hanno un blocco `persistence:` (`enabled`, `storageClass`, `size`, `accessModes`) che genera una PVC. In certificazione, per un'app con stato:
- quale **StorageClass** e quale reclaim policy (`Retain` più sicuro per un database);
- **access mode** compatibile con repliche e nodi;
- **dimensione** adeguata e possibilità di espansione (`allowVolumeExpansion`);
- **backup**: un PV non è un backup.

Da aggiungere alla tabella di diagnosi:

| Sintomo | Comandi | Cosa cercare |
|---|---|---|
| PVC `Pending` | `kubectl describe pvc` | StorageClass inesistente, nessun PV compatibile (classe, dimensione, access mode), PV `Released` |
| Pod `Pending` con `unbound ... PersistentVolumeClaims` | `describe pod`, `get pvc` | la PVC non è `Bound` |
| `ContainerCreating` con `Multi-Attach error` | `describe pod` | volume RWO già montato su un altro nodo |
| PVC bloccata in `Terminating` | `get pvc -o jsonpath='{.metadata.finalizers}'` | un Pod la usa ancora (`pvc-protection`) |
| file montato "non trovato" dall'app | `kubectl exec ... -- ls -la <mountPath>` | nome del file diverso da quello letto dal codice (`items.path`, file scritto con altro nome) |