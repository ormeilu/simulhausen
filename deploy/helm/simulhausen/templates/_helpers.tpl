{{- define "simulhausen.name" -}}
{{- printf "%s-admin" .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- define "simulhausen.selector" -}}
app.kubernetes.io/name: simulhausen
app.kubernetes.io/instance: {{ .Release.Name | quote }}
{{- end -}}
