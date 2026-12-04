# Lab Kubernetes — formazione_sou_k8s

## Moduli


| # | Modulo | Cosa impari | Obiettivo con la Flask App |
|---|---|---|---|
| 0 | **Ambiente** | Minikube, kubeconfig, context, architettura (control plane, nodo, kubelet) | Cluster sano e leggibile |
| 1 | **Pod** | Anatomia di un manifest (`apiVersion`, `kind`, `metadata`, `spec`), ciclo di vita, restart | La app gira in un Pod singolo |
| 2 | **Namespace e Label** | Isolamento, selector, `-n`, `-l` | Pod nel namespace `formazione-sou` |
| 3 | **Deployment** | ReplicaSet, self-healing, scaling, rolling update, rollback | 3 repliche, update tra due tag Git |
| 4 | **Service** | ClusterIP / NodePort, endpoint, DNS interno | App raggiungibile dentro e fuori dal cluster |
| 5 | **Probe e Risorse** | Liveness/readiness, requests/limits | Collegamento al dimensionamento affrontato in certificazione |
| 6 | **ConfigMap e Secret** | Variabili d'ambiente, volumi, perché un Secret non è cifrato | Messaggio `hello` configurabile senza rebuild |
| 7 | **Ingress** | Ingress Controller (addon Minikube), regole host/path | `http://flask.local` |
| 8 | **Storage** | Volume, PV, PVC, StorageClass | Dati che sopravvivono al Pod |
| 9 | **StatefulSet** | Identità stabile, Headless Service | Su un DB di esempio, non sulla Flask App |
| 10 | **RBAC** | ServiceAccount, Role, RoleBinding | Gli stessi permessi che servono a Jenkins per fare deploy |
| 11 | **Chiusura del cerchio** | Confronto tra manifest e template Helm | Rileggere il proprio chart capendo ogni riga |

---

Ogni modulo segue lo stesso ciclo:

1. **Concetto** — cos'è l'oggetto e quale problema risolve.
2. **Manifest a mano** — campo per campo, niente copia-incolla da `--dry-run`.
3. **Apply e osservazione** — `get`, `describe`, `logs`, eventi: cosa ha fatto il control plane.
4. **Previsione** — *prima di guardare*, ipotizzare cosa succederà.
5. **Rompere di proposito** — tag sbagliato, label che non matcha, porta errata → diagnosi → fix.
6. **Aggancio DevOps** — dove si ritrova l'oggetto nel chart Helm e nella pipeline.

## Ambiente

```
Mac → Colima (VM, VZ, x86_64, 2 CPU / 3 GiB) → Docker → container "minikube" → kubelet + control plane → Pod
```

minikube v1.38.1 · Kubernetes v1.35.1 · driver docker · nodo `192.168.49.2` (non raggiungibile dal Mac)

Struttura del repo:

```
lab/
├── README.md
├── 00-ambiente/
├── 01-pod/
├── 02-namespace-labels/
├── 03-deployment/
├── 04-service/
└── ...
```

Namespace: `default` solo nel modulo 01, poi **`lab`** (più `lab-dev`/`lab-prod` per gli esercizi). `formazione-sou` resta della pipeline Jenkins/Helm e non si tocca. Si scrive sempre `-n <namespace>` esplicito.

---

## 00 — Ambiente e architettura

**Domanda guida:** chi c'è nel cluster e come gli parla `kubectl`?

### Concetti

| Componente | Ruolo |
|---|---|
| **kube-apiserver** | unico punto di accesso; l'unico che parla con etcd |
| **etcd** | database chiave/valore dello stato desiderato |
| **scheduler** | sceglie il nodo per i Pod senza nodo (scrive `nodeName`); non esegue nulla |
| **controller-manager** | loop di riconciliazione: stato reale → stato desiderato |
| **kubelet** | servizio systemd sul nodo (non è un Pod); avvia i container dei Pod del suo nodo |
| kube-proxy · coredns · storage-provisioner | componenti di nodo / add-on, **non** control plane |

Idea chiave: **un manifest dichiara lo stato desiderato**, salvato in etcd; i controller lavorano in loop per farlo diventare reale.

### Percorso

**A. Come kubectl trova il cluster**
```bash
kubectl config view --minify   # kubeconfig attivo: clusters (dove), users (chi), contexts (coppia + namespace)
kubectl cluster-info           # indirizzo dell'API server
```
→ Il server è `https://127.0.0.1:32771`, non `192.168.49.2`: la rete del nodo è dentro Colima, minikube pubblica la porta dell'API server su localhost.

**B. kubectl è solo un client REST**
```bash
kubectl get nodes -v=6         # ultima riga: verb=GET url=.../api/v1/nodes status=200 OK
kubectl get nodes -v=8         # anche header e body (troncato)
kubectl get --raw /api/v1/namespaces   # body JSON grezzo, senza formattazione di kubectl
```
→ Le altre righe di `-v=6` sono log interni (`I1109 ... loader.go` = livello, data, PID, file sorgente). Nel JSON: `kind: NamespaceList`, `items`, `resourceVersion` (versione in etcd), `managedFields` (chi ha scritto quale campo).

**C. I componenti dal vivo**
```bash
kubectl get pods -n kube-system -o wide   # -n: namespace · -o wide: colonne IP e NODE
minikube ssh                               # entra nel nodo
ls /etc/kubernetes/manifests/              # static pod: YAML avviati direttamente dal kubelet
sudo systemctl status kubelet --no-pager   # il kubelet è un servizio, non un Pod
exit
```
→ Il nome rivela chi ha creato il Pod: `etcd-minikube` (nome-nodo) = **static pod** · `coredns-7d764666f9-5bs76` (hash-suffisso) = **Deployment** · `kube-proxy-l2l6d` (suffisso) = **DaemonSet**. IP `192.168.49.2` = rete dell'host; `10.244.x.x` = rete dei Pod.

**D. Cosa espone l'API**
```bash
kubectl api-resources                      # tipi di oggetto disponibili
kubectl explain pod.spec.containers        # documentazione dello schema, dal cluster stesso
```

**E. Esperimento: togliere lo scheduler**
```bash
minikube ssh -- sudo mv /etc/kubernetes/manifests/kube-scheduler.yaml /tmp/   # il kubelet ferma lo static pod
kubectl run sonda --image=nginx            # Pod usa e getta (imperativo, solo come sonda)
kubectl get pod sonda -o wide              # Pending, NODE <none>
minikube ssh -- sudo mv /tmp/kube-scheduler.yaml /etc/kubernetes/manifests/
kubectl get pod sonda -o wide -w           # Running: STESSO Pod (AGE continua), NODE=minikube
kubectl delete pod sonda
```
→ Il nodo c'era, mancava **chi lo sceglie**. L'API ha salvato il Pod, lo scheduler l'ha assegnato appena tornato, il kubelet l'ha avviato.

### Il flusso di creazione (asincrono)

```
1. kubectl ──POST pod──▶ apiserver ──salva──▶ etcd        (nodeName vuoto)
   kubectl ◀──201 Created──                               ← il client ha finito qui
2. scheduler ──watch──▶ "pod senza nodo" ──binding nodeName=minikube──▶ apiserver ──▶ etcd
3. kubelet   ──watch──▶ "pod per me" ──▶ runtime: pull + avvio ──status Running──▶ apiserver
```
L'API server **non chiama** lo scheduler: sono scheduler e kubelet a osservare l'API (watch). Per questo `apply` torna subito anche con il Pod ancora `Pending`.

### Diagnosi
- `Pending` **senza eventi** → nessuno schedula (scheduler assente).
- `Pending` con **`FailedScheduling`** → scheduler presente, nessun nodo adatto (il motivo è nell'evento).

---

## 01 — Pod

**Domanda guida:** cos'è l'unità minima che Kubernetes esegue, e quanto è "fragile"?

### Concetti
- Il Pod è un **involucro**: uno o più container che condividono **rete** (IP, `localhost`, porte) e volumi. Gira sempre su **un solo nodo**.
- **Mortale**: il kubelet riavvia i *container*; un *Pod* cancellato non rinasce → servono i Deployment.
- **Quasi immutabile**: si cambiano pochi campi (es. `image`); il resto richiede delete + apply.
- Campi obbligatori: `apiVersion`, `kind`, `metadata`. `spec` = desiderato · `status` = reale (lo scrive Kubernetes).
- `containerPort` è **informativo**. Tag `latest` → `imagePullPolicy: Always` (meglio tag Git).

```yaml
apiVersion: v1                  # gruppo core, versione v1
kind: Pod
metadata:
  name: flask                   # univoco nel namespace
  labels:
    app: flask
spec:
  containers:
    - name: flask               # nome del container DENTRO il Pod
      image: valeriomecocci/flask-app:latest
      ports:
        - containerPort: 5000
```

### Percorso

**A. Validare prima di creare**
```bash
kubectl explain pod.spec.containers.ports
kubectl apply -f lab/01-pod/pod.yaml --dry-run=server   # l'API valida senza salvare (prova kind: Pood)
```

**B. Creare osservando cosa viaggia**
```bash
kubectl apply -f lab/01-pod/pod.yaml -v=8 2>&1 | grep -E 'verb=|Body'   # 2>&1: i log sono su stderr
kubectl get pod flask -o wide -w          # Pending → ContainerCreating → Running (Ctrl+C)
```
→ `apply` = **GET** `/api/v1/namespaces/default/pods/flask` (404, non esiste) → **POST** con il manifest in JSON (201 Created). Se esiste già: GET 200 → **PATCH**. Client sempre kubectl, server sempre l'apiserver.

**C. Ispezionare**
```bash
kubectl describe pod flask        # riepilogo + eventi: Scheduled, Pulling, Pulled, Created, Started
kubectl get pod flask -o yaml     # oggetto completo: default aggiunti (restartPolicy, nodeName...) + status
kubectl logs flask                # stdout/stderr del container
kubectl exec -it flask -- sh      # shell nel container: hostname = nome del Pod, /etc/resolv.conf → coredns
```

**D. Raggiungere l'app dal Mac**
```bash
kubectl port-forward pod/flask 8080:5000   # pod/flask = risorsa Pod "flask" (sintassi tipo/nome)
curl localhost:8080                         # → hello world
```
→ Tunnel Mac → apiserver → kubelet → porta 5000 della **rete del Pod** (arriva a chi ascolta su quella porta). Solo debug.

**E. Container vs Pod ("Killing Containers")**
```bash
minikube ssh -- docker ps --filter name=k8s_flask_flask --format '{{.ID}} {{.Names}}'
minikube ssh -- docker kill <ID>          # uccide il container bypassando Kubernetes
kubectl get pod flask -w                  # RESTARTS 1, stesso Pod (nome, IP, età)
minikube ssh -- docker ps -a --filter name=k8s_flask_flask   # due container: uno Exited, uno Up
kubectl delete pod flask                  # SIGTERM → 30s grace period → SIGKILL
kubectl get pods                          # il Pod non c'è più: nessuno lo ricrea
```
→ Dopo il kill, `exec` entra nel **nuovo** container; `hostname` risponde ancora `flask` perché è il nome del Pod.

**F. Rompere: immagine sbagliata** — tag `non-esiste` → `ErrImagePull` → `ImagePullBackOff` (motivo negli eventi). Rimesso il tag giusto basta `apply`: `image` è modificabile.

**G. Rompere: immutabilità** — cambio di `containerPort` → *pod updates may not change fields...* → serve delete + apply.

**H. Due container, un Pod**
```yaml
    - name: sidecar
      image: curlimages/curl          # immagine ufficiale di curl
      command: ["sleep", "3600"]      # sostituisce il comando di default, lo tiene vivo
```
```bash
kubectl get pod flask-sidecar                                    # READY 2/2
kubectl exec flask-sidecar -c sidecar -- curl -s localhost:5000  # -c: scegli il container
kubectl logs flask-sidecar -c flask                              # la richiesta arrivata a flask
kubectl delete -f lab/01-pod/                                     # cancella gli oggetti di tutta la cartella
```
→ Stesso Pod = stesso `localhost`.

**Extra. Simulare un CrashLoopBackOff**
```yaml
      command: ["python", "app_che_non_esiste.py"]
```
```bash
kubectl get pod flask-crash -w                              # Error → CrashLoopBackOff, RESTARTS sempre più lenti
kubectl describe pod flask-crash | grep -A5 "Last State"    # Reason + Exit Code (qui 2)
kubectl logs flask-crash --previous                         # log del container crashato
kubectl logs flask-crash                                    # alternativa se --previous fallisce
minikube ssh -- docker logs <ID Exited>                     # ultima risorsa: direttamente al runtime
```
→ Il processo termina, il kubelet riavvia con attese crescenti (10s, 20s, 40s… max 5 min). Il Pod esiste, **è il processo che muore**. Un'app viva ma che risponde male non va in CrashLoop: la intercettano le liveness probe.

### Diagnosi

| Stato | Causa | Comandi |
|---|---|---|
| `ErrImagePull` / `ImagePullBackOff` | immagine/tag inesistente, registry irraggiungibile | `describe` (eventi) |
| `CrashLoopBackOff` | il processo principale termina in loop | `describe` (Last State) + `logs --previous` |

Exit code: `1`/`2` errore app · `127` comando non trovato · `137` SIGKILL/OOMKilled · `0` terminato "bene" ma riavviato comunque (`restartPolicy: Always`, prova con `sh -c "sleep 5; exit 0"`).

---

## 02 — Namespace e label

**Domanda guida:** come si organizzano e si ritrovano gli oggetti?

### Concetti
- **Namespace** — isola i **nomi**, è il confine per RBAC e quote. **Non isola la rete** (servono NetworkPolicy). Nomi validi DNS (minuscole, numeri, trattini). Cancellarlo cancella tutto a cascata.
- Oggetti **namespaced** (Pod, Service, ConfigMap) vs **cluster-scoped** (Node, Namespace, PersistentVolume).
- **Label** — etichetta chiave/valore **sull'oggetto** (`metadata.labels`). Un Pod ha label, non selector.
- **Selector** — **ricerca** sulle label; sta in chi cerca: nel comando (`-l`) o in Deployment/Service (`spec.selector`).
  > Label = l'adesivo sulla scatola. Selector = "portami tutte le scatole con l'adesivo *flask*".
- **Annotation** — metadati descrittivi, non selezionabili.

### Percorso

**A. Esplorare**
```bash
kubectl get ns                              # default, kube-system, kube-public, kube-node-lease
kubectl api-resources --namespaced=true     # tipi dentro un namespace
kubectl api-resources --namespaced=false    # tipi a livello di cluster
```

**B. Namespace dichiarativi** (`namespaces.yaml`: `lab`, `lab-dev`, `lab-prod` separati da `---`)
```bash
kubectl apply -f lab/02-namespace-labels/namespaces.yaml
kubectl get ns --show-labels                # + kubernetes.io/metadata.name, aggiunta in automatico
```

**C. Stesso nome, namespace diversi** (tre Pod `flask` con `metadata.namespace` nel manifest)
```bash
kubectl get pods                            # vuoto: guarda in default ("il mio Pod è sparito")
kubectl get pods -n lab-dev                 # namespace specifico
kubectl get pods -A                         # tutti, con colonna NAMESPACE
```

**D. Label e selector** — *prevedere l'output prima di lanciare*
```bash
kubectl get pods -A --show-labels           # tutte le label
kubectl get pods -A -L env,tier             # -L maiuscolo: una colonna per chiave
kubectl get pods -A -l env=dev              # -l minuscolo: filtra · uguaglianza
kubectl get pods -A -l env!=prod            # diverso
kubectl get pods -A -l app=flask,env=prod   # virgola = AND
kubectl get pods -A -l 'env in (dev,prod)'  # set-based (virgolette per la shell)
kubectl get pods -A -l tier                 # la chiave esiste
kubectl get pods -A -l '!tier'              # la chiave non esiste
kubectl logs -n lab-dev -l app=flask        # selector anche su logs, delete...
```

**E. Label imperative e drift**
```bash
kubectl label pod flask -n lab-dev owner=valerio
kubectl apply -f lab/02-namespace-labels/pods.yaml   # owner SOPRAVVIVE
kubectl label pod flask -n lab-dev owner-            # trattino finale = rimuovi
```
→ `apply` gestisce solo i campi che ha scritto lui: la modifica manuale resta nel cluster ma non nel repo (**drift**). Per questo si modifica solo da Git.

**F. I namespace non isolano la rete**
```bash
kubectl get pod flask -n lab-prod -o wide   # IP del Pod di prod
kubectl run sonda -n lab-dev --rm -it --image=curlimages/curl --restart=Never -- curl -s <IP>:5000
#   --rm: cancella alla fine · -it: interattivo · --restart=Never: Pod semplice · dopo --: il comando
```
→ `hello world`: dev raggiunge prod.

**G. Rompere**
- `apply -f pods.yaml -n default` con `namespace: lab-dev` nel file → conflitto, kubectl rifiuta (`-n` vale solo per manifest senza namespace).
- Namespace `lab_test` → nome non valido (ecco perché `formazione_sou_k8s` → `formazione-sou`).

**H. Cascata**
```bash
kubectl delete ns lab-dev                   # sparisce anche il Pod
kubectl delete -f lab/02-namespace-labels/pods.yaml --ignore-not-found
kubectl delete ns lab-prod                  # resta solo "lab"
```

---

## 03 — Deployment

**Domanda guida:** come rendo il Pod resiliente e aggiornabile senza downtime?

### Concetti

```
Deployment  ── versioni: rolling update, rollback, history
    │ crea
ReplicaSet  ── N repliche identiche: self-healing, scaling
    │ crea
Pod × N
```
- Cambiare il **template** (es. `image`) = nuova versione = **nuovo ReplicaSet**. Cambiare `replicas` no.
- I vecchi ReplicaSet restano a 0 repliche: sono la **storia** per il rollback.
- Il ReplicaSet conta i Pod che **matchano il selector**, non quelli che ha creato.
- Tre gruppi di label **indipendenti**:

```yaml
metadata:
  labels:
    app: flask            # ① label del DEPLOYMENT (non passa ai Pod, il selector non la usa)
spec:
  selector:
    matchLabels:
      app: flask-hello    # ③ RICERCA dei Pod — deve coincidere con ② — immutabile
  template:
    metadata:
      labels:
        app: flask-hello  # ② label copiate sui POD
```

```yaml
apiVersion: apps/v1                 # gruppo "apps"
kind: Deployment
metadata:
  name: flask-deploy
  namespace: lab
  labels:
    app: flask
  annotations:
    kubernetes.io/change-cause: "prima versione v1"   # appare in rollout history
spec:
  replicas: 3
  revisionHistoryLimit: 5           # vecchi ReplicaSet conservati
  minReadySeconds: 5                # pronto da 5s = disponibile (rallenta il rollout per osservarlo)
  selector:
    matchLabels:
      app: flask-hello
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1                   # max 4 Pod durante l'update
      maxUnavailable: 0             # mai sotto 3 disponibili: zero downtime
  template:                         # lo stampo: è un Pod spec annidato, senza nome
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

### Percorso

**A. Creazione e gerarchia**
```bash
kubectl get all -n lab                              # namespace pulito (get all ≠ davvero tutto)
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl get deploy,rs,pods -n lab                   # più tipi in un comando
kubectl get deploy,rs,pods -n lab --show-labels     # get mostra i NOMI, non le label
```
→ Nomi: `deployment.apps/flask-deploy` (`.apps` = gruppo API) → `flask-deploy-7577cb7c74` (+ `pod-template-hash`) → `flask-deploy-7577cb7c74-jzp4k` (+ suffisso casuale). Lo stesso schema di `coredns` nel modulo 00.

| Deployment | | ReplicaSet | |
|---|---|---|---|
| `READY` | pronti / desiderati | `DESIRED` | Pod che deve avere |
| `UP-TO-DATE` | Pod con il template attuale | `CURRENT` | Pod esistenti (qualsiasi stato) |
| `AVAILABLE` | pronti da `minReadySeconds` | `READY` | Pod pronti |

```bash
kubectl get pod <pod> -n lab -o jsonpath='{.metadata.ownerReferences[0].kind}/{.metadata.ownerReferences[0].name}{"\n"}'
#   -o jsonpath: estrae un campo · ownerReferences: chi possiede l'oggetto (Pod → RS → Deployment)
```

**B. Self-healing**
```bash
kubectl get pods -n lab -l app=flask-hello -w       # terminale 1 — label dei POD (②)
kubectl delete pod <pod> -n lab                      # terminale 2
kubectl describe rs <rs> -n lab | tail -5            # evento SuccessfulCreate
```
→ `Terminating` + un Pod **nuovo** (nome e IP diversi). Con `-l app=flask` il watch restava muto: quella è la label del Deployment (①), nessun Pod la ha. Primo debug di un selector che non matcha.

**C. Scaling: dichiarativo vs imperativo**
```bash
# replicas: 5 nel file
kubectl apply -f lab/03-deployment/deployment.yaml   # +2 Pod, STESSO ReplicaSet
kubectl scale deployment flask-deploy -n lab --replicas=2
kubectl apply -f lab/03-deployment/deployment.yaml   # torna a 5
```
→ A differenza della label del modulo 02, `replicas` è nel manifest: `apply` lo considera suo e lo riallinea.

**D. Pod orfano**
```bash
kubectl label pod <pod> -n lab app-                  # toglie la label usata dal selector
kubectl get pods -n lab -L app                       # Pod senza label vivo + un Pod nuovo
kubectl get pod <pod> -n lab -o jsonpath='{.metadata.ownerReferences}{"\n"}'   # vuoto
kubectl delete pod <pod> -n lab
```
→ Il RS non lo vede più, ne crea un altro e lo abbandona (nessuno lo ricreerà).

**E. Rolling update**
```bash
kubectl get rs -n lab -w                             # terminale 1
# nel file: image ...:v2 + change-cause "update a v2"
kubectl apply -f lab/03-deployment/deployment.yaml
kubectl rollout status deployment/flask-deploy -n lab        # segue l'update fino alla fine
kubectl rollout history deployment/flask-deploy -n lab       # revisioni + change-cause
kubectl rollout history deployment/flask-deploy -n lab --revision=2   # template di una revisione
kubectl port-forward deployment/flask-deploy -n lab 8080:5000         # verifica la risposta
```
→ Vecchio RS 3→0, nuovo RS 0→3: crea 1 nuovo, aspetta che sia disponibile, spegne 1 vecchio. `apply` senza modifiche non fa nulla; con `:latest` ripubblicato il template non cambia e non parte l'update (serve `rollout restart`) → motivo dei **tag Git**.

**F. Rollback**
```bash
kubectl rollout undo deployment/flask-deploy -n lab              # revisione precedente
kubectl rollout undo deployment/flask-deploy -n lab --to-revision=1
```
→ Riattiva il vecchio RS, il rollback diventa una nuova revisione. È **imperativo** → drift con Git: in emergenza `undo` (o `helm rollback`), poi `git revert`.

**G. Rompere**
- **Immagine inesistente** → 3 vecchi `Running` + 1 nuovo `ImagePullBackOff`: l'app risponde (`maxUnavailable: 0`). Dopo 600s `ProgressDeadlineExceeded` (`kubectl describe deployment ... | grep -A3 Conditions`). Fix nel file + `apply`.
- **Selector ≠ label del template** → l'API rifiuta.
- **Cambio di selector** su Deployment esistente → *field is immutable* (Helm usa selector fissi `app.kubernetes.io/*`).

**H. Aggancio Helm**
```bash
helm list -n formazione-sou                          # release installate
helm get manifest <release> -n formazione-sou | grep -A40 'kind: Deployment'   # YAML finale generato
```

---

## 04 — Service

**Domanda guida:** come raggiungo Pod che cambiano continuamente nome e IP?

### Concetti

```
client ──▶ Service flask-svc (ClusterIP fisso + nome DNS)
               │ selector: app=flask-hello
               ▼
          EndpointSlice [10.244.0.21:5000, ...22:5000, ...23:5000]
               │ kube-proxy (iptables sul nodo)
               ▼
          un Pod a caso
```
- Il Service **non conosce il Deployment**: trova i Pod tramite label (②).
- **EndpointSlice**: lista aggiornata IP:porta dei Pod che matchano e sono pronti.
- Il ClusterIP è **virtuale**: esiste solo nelle regole di kube-proxy.
- **Service discovery** = DNS di CoreDNS: `<service>.<namespace>.svc.cluster.local`.

| Tipo | Raggiungibile da | Nota |
|---|---|---|
| `ClusterIP` (default) | solo dentro il cluster | base di tutti gli altri |
| `NodePort` | `IP-nodo:30000-32767` | include un ClusterIP |
| `LoadBalancer` | IP esterno del cloud | su minikube: `minikube tunnel` |

Porte: `port` = del Service · `targetPort` = del container (5000) · `nodePort` = sul nodo.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: flask-svc               # diventa anche il nome DNS
  namespace: lab
spec:
  type: ClusterIP
  selector:
    app: flask-hello            # label dei POD, non del Deployment
  ports:
    - name: http
      port: 80                  # il client chiama flask-svc:80
      targetPort: 5000          # arriva al container sulla 5000
```

### Percorso

**A. Creazione ed endpoint**
```bash
kubectl apply -f lab/04-service/service-clusterip.yaml
kubectl get svc -n lab                              # CLUSTER-IP 10.96.x.x (rete diversa dai Pod)
kubectl describe svc flask-svc -n lab               # Selector, TargetPort, Endpoints
kubectl get pods -n lab -l app=flask-hello -o wide  # gli IP devono coincidere con gli Endpoints
kubectl get endpointslices -n lab -l kubernetes.io/service-name=flask-svc   # (endpoints è deprecato)
```

**B. Service discovery con il DNS**
```bash
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc   # per nome, porta 80. Raggiungibile anche con  curl <IP service>:80
kubectl run sonda --rm -it --image=curlimages/curl --restart=Never -- curl -s --max-time 3 flask-svc   # da default: FALLISCE
kubectl run sonda --rm -it --image=curlimages/curl --restart=Never -- curl -s flask-svc.lab.svc.cluster.local   # FQDN: ok
kubectl exec -n lab deploy/flask-deploy -- cat /etc/resolv.conf   # nameserver = CoreDNS · search = suffissi provati
kubectl run dns -n lab --rm -it --image=busybox:1.36 --restart=Never -- nslookup flask-svc   # risolve al ClusterIP
```
→ Il nome corto funziona solo nello stesso namespace grazie alla riga `search`.

**C. Load balancing**
```bash
kubectl run sonda -n lab --rm -it --image=curlimages/curl --restart=Never -- \
  sh -c 'for i in $(seq 1 12); do curl -s flask-svc; echo; done'   # 12 richieste
kubectl logs -n lab -l app=flask-hello --prefix --since=1m           # --prefix: nome del Pod su ogni riga
```
→ Richieste distribuite **a caso** tra i 3 Pod.

**D. Gli endpoint seguono i Pod, il Service resta**
```bash
kubectl get endpointslices -n lab -l kubernetes.io/service-name=flask-svc -w   # terminale 1
kubectl get svc flask-svc -n lab                                  # annota il CLUSTER-IP
kubectl delete pod -n lab -l app=flask-hello --wait=false         # cancella tutti i Pod
kubectl get svc flask-svc -n lab                                  # stesso CLUSTER-IP
```

**E. Sotto il cofano**
```bash
minikube ssh -- sudo iptables -t nat -L KUBE-SERVICES -n | grep flask   # ClusterIP:80 → catena KUBE-SVC-...
minikube ssh -- sudo iptables -t nat -L KUBE-SVC-<suffisso> -n          # 3 regole "statistic mode random"
kubectl run sonda -n lab --rm -it --image=busybox:1.36 --restart=Never -- ping -c 2 -W 2 flask-svc   # non risponde
```
→ Il ping fallisce anche se il Service funziona: l'IP è virtuale e le regole coprono solo TCP:80.

**F. NodePort: dall'esterno**
```bash
kubectl apply -f lab/04-service/service-nodeport.yaml   # PORT(S) 80:30080/TCP
minikube ssh -- curl -s localhost:30080                  # dal nodo: ok
curl --max-time 3 192.168.49.2:30080                     # dal Mac: NO (nodo dentro Colima)
minikube service flask-nodeport -n lab --url             # tunnel Mac → Service (resta attivo)
```
→ `port-forward` = un solo Pod via apiserver · `minikube service` = il Service con load balancing. Extra: `type: LoadBalancer` → `EXTERNAL-IP <pending>` finché non si lancia `minikube tunnel`.

**G. Rompere**
- **Selector `app: flask`** (label del Deployment) → `Endpoints: <none>`, il DNS risolve ma nessuno risponde.
- **`targetPort: 8080`** → endpoint presenti ma `:8080` → *connection refused*. Controllare anche la porta.
- **Porte con nome**: `name: http` sul `containerPort` + `targetPort: http` nel Service → il Service segue la porta dell'app.

**H. Aggancio Helm**
```bash
helm get manifest <release> -n formazione-sou | grep -B2 -A20 'kind: Service'
kubectl get svc,endpointslices -n formazione-sou
kubectl delete -f lab/04-service/service-nodeport.yaml   # flask-svc resta per i prossimi moduli
```

---
