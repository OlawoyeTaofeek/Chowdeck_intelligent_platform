# Extra trusted CA certificates for image builds

Put any `*.crt` (PEM) file here and every image built from `docker/` trusts it.

Why: antivirus HTTPS scanning (e.g. Avast "Web/Mail Shield") or a corporate proxy
re-signs HTTPS traffic with its own root certificate. Windows trusts it, a fresh
Linux container does not, so downloads during `docker compose build` fail with
"unable to get local issuer certificate".

Export the root from Windows (PowerShell), e.g. for Avast:

    $c = Get-ChildItem Cert:\LocalMachine\Root | ? Subject -like "*Avast Web/Mail Shield Root*"
    "-----BEGIN CERTIFICATE-----`n" + [Convert]::ToBase64String($c.RawData,'InsertLineBreaks') +
      "`n-----END CERTIFICATE-----" | Set-Content docker\certs\avast-root.crt -Encoding ascii

These certificates are machine-specific and git-ignored. Leave the folder empty
on machines without HTTPS interception.
