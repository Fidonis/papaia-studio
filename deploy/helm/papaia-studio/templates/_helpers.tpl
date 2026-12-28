{{/*
Shared helpers of the papaia Studio chart.
*/}}

{{- define "papaia-studio.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "papaia-studio.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/* Name of one component's resources: <fullname>-<component>. */}}
{{- define "papaia-studio.componentName" -}}
{{- printf "%s-%s" (include "papaia-studio.fullname" .root) .component | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "papaia-studio.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "papaia-studio.labels" -}}
helm.sh/chart: {{ include "papaia-studio.chart" . }}
app.kubernetes.io/name: {{ include "papaia-studio.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: papaia-studio
{{- with .Values.global.commonLabels }}
{{ toYaml . }}
{{- end }}
{{- end }}

{{/* Labels of one component. Call with (dict "root" $ "component" "gateway"). */}}
{{- define "papaia-studio.componentLabels" -}}
{{ include "papaia-studio.labels" .root }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "papaia-studio.selectorLabels" -}}
app.kubernetes.io/name: {{ include "papaia-studio.name" .root }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "papaia-studio.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "papaia-studio.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/* Image reference of a papaia Studio component. Call with (dict "root" $ "values" .Values.gateway). */}}
{{- define "papaia-studio.image" -}}
{{- $tag := .values.tag | default .root.Values.global.imageTag | default .root.Chart.AppVersion -}}
{{- printf "%s/%s:%s" .root.Values.global.imageRegistry .values.image $tag }}
{{- end }}

{{- define "papaia-studio.secretName" -}}
{{- required "existingSecret is required: create a Secret with the keys listed in values.yaml" .Values.existingSecret }}
{{- end }}

{{- define "papaia-studio.publicUrl" -}}
{{- printf "https://%s" .Values.hosts.shell }}
{{- end }}

{{- define "papaia-studio.usercontentUrl" -}}
{{- printf "https://%s" .Values.hosts.usercontent }}
{{- end }}

{{/* In-cluster URL of a component service (all components listen on 8080). */}}
{{- define "papaia-studio.serviceUrl" -}}
{{- $tls := and .root.Values.internalTls.enabled (eq .component "control-plane") }}
{{- printf "%s://%s:8080" (ternary "https" "http" $tls) (include "papaia-studio.componentName" .) }}
{{- end }}

{{/* Internal TLS (ADR-0073): the Secret of one service, mounted read-only. */}}
{{- define "papaia-studio.internalTlsVolume" -}}
- name: internal-tls
  secret:
    secretName: {{ required (printf "internalTls.secrets.%s is required when internalTls.enabled is true" .key) (index .root.Values.internalTls.secrets .key) }}
    defaultMode: 0400
{{- end }}

{{- define "papaia-studio.internalTlsMount" -}}
- name: internal-tls
  mountPath: /etc/papaia-studio/tls
  readOnly: true
{{- end }}

{{/* Environment shared by every papaia Studio container. */}}
{{- define "papaia-studio.commonEnv" -}}
- name: PAPAIA_STUDIO_SECURITY_PROFILE
  value: {{ .Values.global.securityProfile | quote }}
- name: PAPAIA_STUDIO_LOG_LEVEL
  value: {{ .Values.global.logLevel | quote }}
- name: PAPAIA_STUDIO_LOG_FORMAT
  value: {{ .Values.global.logFormat | quote }}
- name: PAPAIA_STUDIO_PUBLIC_URL
  value: {{ include "papaia-studio.publicUrl" . | quote }}
- name: PAPAIA_STUDIO_USERCONTENT_URL
  value: {{ include "papaia-studio.usercontentUrl" . | quote }}
- name: PAPAIA_STUDIO_TENANT_DEFAULT
  value: {{ .Values.global.tenantDefault | quote }}
- name: PAPAIA_STUDIO_SYSLOG_TARGET
  value: {{ .Values.telemetry.syslogTarget | quote }}
- name: PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ .Values.telemetry.otlpEndpoint | quote }}
{{- end }}

{{/* One environment variable from the existing Secret. Call with (dict "root" $ "name" "X" "key" "y"). */}}
{{- define "papaia-studio.secretEnv" -}}
- name: {{ .name }}
  valueFrom:
    secretKeyRef:
      name: {{ include "papaia-studio.secretName" .root }}
      key: {{ .key }}
{{- end }}

{{/* Pod-level settings shared by every papaia Studio pod. */}}
{{- define "papaia-studio.podDefaults" -}}
serviceAccountName: {{ include "papaia-studio.serviceAccountName" . }}
automountServiceAccountToken: false
enableServiceLinks: false
securityContext:
  {{- toYaml .Values.podSecurityContext | nindent 2 }}
{{- with .Values.global.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/* HTTP probes on the health endpoints of docs/operations/monitoring.md. */}}
{{- define "papaia-studio.probes" -}}
startupProbe:
  httpGet: {path: /healthz, port: http}
  periodSeconds: 5
  failureThreshold: 30
livenessProbe:
  httpGet: {path: /healthz, port: http}
  periodSeconds: 10
  timeoutSeconds: 3
  failureThreshold: 3
readinessProbe:
  httpGet: {path: /readyz, port: http}
  periodSeconds: 5
  timeoutSeconds: 3
  failureThreshold: 2
{{- end }}

{{/* Probes for services that expose liveness only (demo connector). */}}
{{- define "papaia-studio.livenessProbes" -}}
startupProbe:
  httpGet: {path: /healthz, port: http}
  periodSeconds: 5
  failureThreshold: 30
livenessProbe:
  httpGet: {path: /healthz, port: http}
  periodSeconds: 10
  timeoutSeconds: 3
  failureThreshold: 3
readinessProbe:
  httpGet: {path: /healthz, port: http}
  periodSeconds: 5
  timeoutSeconds: 3
  failureThreshold: 2
{{- end }}

{{/* Scheduling keys of a component. */}}
{{- define "papaia-studio.scheduling" -}}
{{- with .nodeSelector }}
nodeSelector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .tolerations }}
tolerations:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .affinity }}
affinity:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .topologySpreadConstraints }}
topologySpreadConstraints:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/* Scheduling keys of a replicated component, with default anti-affinity.
Call with (dict "root" $ "component" "gateway" "values" .Values.gateway).
Replicas on one node fail together, so unless the component sets its own
`affinity`, its pods prefer (or require) different nodes
(highAvailability.podAntiAffinity). */}}
{{- define "papaia-studio.schedulingHA" -}}
{{- $v := .values }}
{{- $ha := .root.Values.highAvailability }}
{{- with $v.nodeSelector }}
nodeSelector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with $v.tolerations }}
tolerations:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- if $v.affinity }}
affinity:
  {{- toYaml $v.affinity | nindent 2 }}
{{- else if eq $ha.podAntiAffinity "preferred" }}
affinity:
  podAntiAffinity:
    preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 100
        podAffinityTerm:
          topologyKey: {{ $ha.topologyKey }}
          labelSelector:
            matchLabels:
              {{- include "papaia-studio.selectorLabels" . | nindent 14 }}
{{- else if eq $ha.podAntiAffinity "required" }}
affinity:
  podAntiAffinity:
    requiredDuringSchedulingIgnoredDuringExecution:
      - topologyKey: {{ $ha.topologyKey }}
        labelSelector:
          matchLabels:
            {{- include "papaia-studio.selectorLabels" . | nindent 12 }}
{{- end }}
{{- with $v.topologySpreadConstraints }}
topologySpreadConstraints:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/* /tmp emptyDir volume. */}}
{{- define "papaia-studio.tmpVolume" -}}
- name: tmp
  emptyDir:
    medium: Memory
    sizeLimit: {{ .Values.tmpSizeLimit }}
{{- end }}

{{/* App Git repository volume of the control plane. */}}
{{- define "papaia-studio.gitClaim" -}}
{{- default (include "papaia-studio.componentName" (dict "root" . "component" "git")) .Values.gitRepos.persistence.existingClaim }}
{{- end }}

{{/* Bundle volume (filesystem storage). */}}
{{- define "papaia-studio.bundlesClaim" -}}
{{- default (include "papaia-studio.componentName" (dict "root" . "component" "bundles")) .Values.bundles.persistence.existingClaim }}
{{- end }}

{{/* PodDisruptionBudget. Call with (dict "root" $ "component" "gateway" "values" .Values.gateway). */}}
{{- define "papaia-studio.pdb" -}}
{{- if .values.pdb.enabled }}
---
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: {{ include "papaia-studio.componentName" . }}
  namespace: {{ .root.Release.Namespace }}
  labels:
    {{- include "papaia-studio.componentLabels" . | nindent 4 }}
spec:
  minAvailable: {{ .values.pdb.minAvailable }}
  selector:
    matchLabels:
      {{- include "papaia-studio.selectorLabels" . | nindent 6 }}
{{- end }}
{{- end }}

{{/* ClusterIP service on port 8080. Call with (dict "root" $ "component" "gateway"). */}}
{{- define "papaia-studio.service" -}}
apiVersion: v1
kind: Service
metadata:
  name: {{ include "papaia-studio.componentName" . }}
  namespace: {{ .root.Release.Namespace }}
  labels:
    {{- include "papaia-studio.componentLabels" . | nindent 4 }}
spec:
  type: ClusterIP
  selector:
    {{- include "papaia-studio.selectorLabels" . | nindent 4 }}
  ports:
    - name: http
      port: 8080
      targetPort: http
      protocol: TCP
    {{- if and .root.Values.internalTls.enabled (eq .component "gateway") }}
    # STS keys for the control plane over TLS (ADR-0073).
    - name: internal
      port: 8081
      targetPort: internal
      protocol: TCP
    {{- end }}
{{- end }}

{{/* Fail early on unsafe or inconsistent values that the JSON schema cannot express. */}}
{{- define "papaia-studio.validate" -}}
{{- if and .Values.builderMcp.enabled (not .Values.builderMcp.host) }}
{{- fail "builderMcp.host is required when builderMcp.enabled is true (the server is published at https://<host>/mcp)" }}
{{- end }}
{{- if and .Values.builderMcp.enabled (or (eq .Values.builderMcp.host .Values.hosts.shell) (eq .Values.builderMcp.host .Values.hosts.usercontent)) }}
{{- fail "builderMcp.host must differ from hosts.shell and hosts.usercontent" }}
{{- end }}
{{- /* A second domain for apps is recommended, not required (E-20); the app host never shares the shell origin. */}}
{{- if eq .Values.hosts.shell .Values.hosts.usercontent }}
{{- fail "hosts.shell and hosts.usercontent must differ: apps never share the shell origin" }}
{{- end }}
{{- if and .Values.redis.enabled .Values.redis.external }}
{{- fail "redis.enabled and redis.external are mutually exclusive" }}
{{- end }}
{{- $gatewayScales := or (gt (int .Values.gateway.replicas) 1) (and .Values.gateway.autoscaling.enabled (gt (int .Values.gateway.autoscaling.maxReplicas) 1)) }}
{{- if and $gatewayScales (not (or .Values.redis.enabled .Values.redis.external)) }}
{{- fail "redis.enabled or redis.external is required when the gateway runs more than one replica or autoscales: per-replica rate limits would multiply every limit by the replica count" }}
{{- end }}
{{- $cpScales := or (gt (int .Values.controlPlane.replicas) 1) .Values.controlPlane.autoscaling.enabled }}
{{- if and $cpScales (not .Values.gitRepos.persistence.existingClaim) (not (has "ReadWriteMany" .Values.gitRepos.persistence.accessModes)) }}
{{- fail "gitRepos.persistence.accessModes must include ReadWriteMany when the control plane runs more than one replica (shared Git repositories, single writer per app)" }}
{{- end }}
{{- if and .Values.mail.enabled (or (not .Values.mail.host) (not .Values.mail.from)) }}
{{- fail "mail.host and mail.from are required when mail.enabled is true" }}
{{- end }}
{{- if and .Values.mail.worksCouncilDigest.enabled (or (not .Values.mail.host) (not .Values.mail.from)) }}
{{- fail "mail.host and mail.from are required when mail.worksCouncilDigest.enabled is true" }}
{{- end }}
{{- if and .Values.mail.enabled (not .Values.mail.starttls) (ne .Values.mail.tls "implicit") }}
{{- fail "mail.starttls may be false only with mail.tls=implicit (port 465): mail never travels unencrypted" }}
{{- end }}
{{- if and .Values.dataSources.fileSources.enabled (not .Values.dataSources.fileSources.existingClaim) }}
{{- fail "dataSources.fileSources.existingClaim is required when file sources are enabled" }}
{{- end }}
{{- if eq .Values.bundles.storage "s3" }}
{{- fail "bundles.storage=s3 is not implemented in this release; use filesystem with a ReadWriteMany claim" }}
{{- end }}
{{- if and .Values.backup.enabled (not .Values.backup.existingSecret) }}
{{- fail "backup.enabled requires backup.existingSecret (key database-url)" }}
{{- end }}
{{- end }}

{{/* Environment of the control plane, shared with the migration Job.
The control plane reads only PAPAIA_STUDIO_CP_* variables (own prefix). */}}
{{- define "papaia-studio.controlPlaneEnv" -}}
- name: PAPAIA_STUDIO_CP_SECURITY_PROFILE
  value: {{ .Values.global.securityProfile | quote }}
- name: PAPAIA_STUDIO_CP_STANDALONE_FOUR_EYES
  value: {{ .Values.governance.fourEyes | quote }}
- name: PAPAIA_STUDIO_CP_LOG_LEVEL
  value: {{ .Values.global.logLevel | quote }}
- name: PAPAIA_STUDIO_CP_DEFAULT_TENANT
  value: {{ .Values.global.tenantDefault | quote }}
- name: PAPAIA_STUDIO_CP_DEFAULT_PRESET
  value: {{ .Values.governance.preset | quote }}
# Longest deputy period (ADR-0074): the suite value unless overridden for Studio.
- name: PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS
  value: {{ default .Values.global.deputyMaxDays .Values.controlPlane.deputyMaxDays | quote }}
{{- with .Values.controlPlane.managerRolesUrl }}
# Build-request tasks link to the Manager's role page (RE-77).
- name: PAPAIA_STUDIO_CP_MANAGER_ROLES_URL
  value: {{ . | quote }}
{{- end }}
{{ include "papaia-studio.secretEnv" (dict "root" . "name" "PAPAIA_STUDIO_CP_DATABASE_URL" "key" "database-url-control-plane") }}
{{ include "papaia-studio.secretEnv" (dict "root" . "name" "PAPAIA_STUDIO_CP_INTERNAL_SECRET" "key" "internal-secret") }}
{{ include "papaia-studio.secretEnv" (dict "root" . "name" "PAPAIA_STUDIO_CP_INTERNAL_APP_HOST_SECRET" "key" "app-host-internal-secret") }}
{{ include "papaia-studio.secretEnv" (dict "root" . "name" "PAPAIA_STUDIO_CP_TRAIL_PSEUDONYM_KEY" "key" "trail-pseudonym-key") }}
{{ include "papaia-studio.secretEnv" (dict "root" . "name" "PAPAIA_STUDIO_CP_TRAIL_MAPPING_KEY" "key" "trail-mapping-key") }}
{{ include "papaia-studio.secretEnv" (dict "root" . "name" "PAPAIA_STUDIO_CP_ATTRIBUTE_SIGNING_KEY" "key" "attribute-signing-key") }}
{{ include "papaia-studio.secretEnv" (dict "root" . "name" "PAPAIA_STUDIO_CP_DATA_ENCRYPTION_KEY" "key" "data-encryption-key") }}
# Principal assertions are minted by the gateway STS, whose issuer is the
# public URL, and verified against the gateway JWKS inside the cluster.
- name: PAPAIA_STUDIO_CP_PRINCIPAL_ISSUER
  value: {{ include "papaia-studio.publicUrl" . | quote }}
{{- if .Values.internalTls.enabled }}
# Internal TLS (ADR-0073): the gateway's internal listener, client
# certificates instead of the shared secrets, verify-full towards PostgreSQL.
- name: PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL
  value: {{ printf "https://%s:8081/.well-known/jwks.json" (include "papaia-studio.componentName" (dict "root" . "component" "gateway")) | quote }}
- name: PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE
  value: mtls
- name: PAPAIA_STUDIO_CP_TLS_CERT_FILE
  value: /etc/papaia-studio/tls/tls.crt
- name: PAPAIA_STUDIO_CP_TLS_KEY_FILE
  value: /etc/papaia-studio/tls/tls.key
- name: PAPAIA_STUDIO_CP_TLS_CA_FILE
  value: /etc/papaia-studio/tls/ca.crt
- name: PGSSLROOTCERT
  value: /etc/papaia-studio/tls/ca.crt
{{- else }}
- name: PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL
  value: {{ printf "%s/.well-known/jwks.json" (include "papaia-studio.serviceUrl" (dict "root" . "component" "gateway")) | quote }}
{{- end }}
- name: PAPAIA_STUDIO_CP_BUNDLE_ROOT
  value: /var/lib/papaia-studio/bundles
- name: PAPAIA_STUDIO_CP_GIT_ROOT
  value: /var/lib/papaia-studio/git
- name: PAPAIA_STUDIO_CP_PORT
  value: "8080"
- name: PAPAIA_STUDIO_CP_RUN_MIGRATIONS
  value: {{ (not .Values.migrations.enabled) | quote }}
# Catalog seed (ADR-0035): governance.catalogSeed mounted read-only.
- name: PAPAIA_STUDIO_CP_CATALOG_SEED_DIR
  value: /etc/papaia-studio/catalog-seed
# Same value as the gateway's token-endpoint allowlist.
- name: PAPAIA_STUDIO_CP_TOKEN_ENDPOINT_ALLOWLIST
  value: {{ join "," .Values.outbound.tokenEndpointAllowlist | quote }}
# Works-council mail digest (ADR-0056); the gateway delivers it.
- name: PAPAIA_STUDIO_CP_WC_DIGEST_ENABLED
  value: {{ .Values.mail.worksCouncilDigest.enabled | quote }}
- name: PAPAIA_STUDIO_CP_WC_DIGEST_WEEKDAY
  value: {{ .Values.mail.worksCouncilDigest.weekday | quote }}
- name: PAPAIA_STUDIO_CP_WC_DIGEST_HOUR
  value: {{ .Values.mail.worksCouncilDigest.hour | quote }}
{{- end }}

