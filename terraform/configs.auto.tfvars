vm_configs = {
  "monitoring" = {
    vmid      = 400
    target_node = "dell-optiplex-melchior"
    name      = "monitoring"
    clone     = "debian-12-cloudinit"
    ip        = "192.168.178.60/24"
    gw        = "192.168.178.1"
    cores     = 4
    memory    = 4096
    disk_size = "100G"
    storage   = "local-lvm"
    tags      = "monitoring"
  }
}


lxc_configs = {
  "adguard" = {
    vmid       = 100
    target_node = "dell-optiplex-melchior"
    hostname   = "adguard-dns"
    ip         = "192.168.178.30/24"
    cpu        = 1
    memory     = 512
    gw         = "192.168.178.1"
    size       = "10G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "adguard"
  },
  "traefik" = {
    vmid       = 101
    target_node = "dell-optiplex-melchior"
    hostname   = "traefik"
    ip         = "192.168.178.31/24"
    cpu        = 1
    memory     = 512
    gw         = "192.168.178.1"
    size       = "10G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "traefik"
  },
  "cloudflare" = {
    vmid       = 102
    target_node = "dell-optiplex-melchior" 
    hostname   = "cloudflare-tunnel"
    ip         = "192.168.178.32/24"
    cpu        = 1
    memory     = 512
    gw         = "192.168.178.1"
    size       = "5G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "cloudflared"
  },
  "tailscale" = {
    vmid       = 103
    target_node = "dell-optiplex-melchior"
    hostname   = "tailscale"
    ip         = "192.168.178.33/24"
    cpu        = 1
    memory     = 512
    gw         = "192.168.178.1"
    size       = "4G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "tailscale"
  },
  # Tor zum NAS: weckt ihn per Wake-on-LAN, wenn jemand ihn braucht
  "nasgate" = {
    vmid       = 104
    target_node = "dell-optiplex-melchior"
    hostname   = "nasgate"
    ip         = "192.168.178.52/24"
    cpu        = 1
    memory     = 512
    gw         = "192.168.178.1"
    size       = "6G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "nasgate"
  },
  # T3 Code: Coding-Agenten (OpenCode mit den Heimserver-Modellen, Claude Code),
  # erreichbar ueber T3 Connect. Kommt nicht ins LAN (firewall/policy.yml).
  "t3code" = {
    vmid       = 105
    target_node = "dell-optiplex-melchior"
    hostname   = "t3code"
    ip         = "192.168.178.34/24"
    cpu        = 4
    memory     = 4096
    gw         = "192.168.178.1"
    size       = "30G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "t3code"
    template   = "local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst"
  },
  "collabora" = {
    vmid       = 201
    target_node = "hp-server-balthasar" 
    hostname   = "collabora"
    ip         = "192.168.178.81/24"
    cpu        = 4
    memory     = 8192
    gw         = "192.168.178.1"
    size       = "18G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "collabora"
  },
  "vaultwarden" = {
    vmid       = 202
    target_node = "dell-optiplex-melchior"
    hostname   = "vaultwarden-server"
    ip         = "192.168.178.82/24"
    cpu        = 1
    memory     = 512
    gw         = "192.168.178.1"
    size       = "15G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "vaultwarden"
  },
  "immich" = {
    vmid       = 204
    target_node = "hp-server-balthasar" 
    hostname   = "immich"
    ip         = "192.168.178.84/24"
    cpu        = 4
    memory     = 6144
    gw         = "192.168.178.1"
    size       = "200G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "immich"
  },
    "qwen3" = {
    vmid       = 205
    target_node = "hp-server-balthasar" 
    hostname   = "qwen3"
    ip         = "192.168.178.85/24"
    cpu        = 6
    memory     = 24576
    gw         = "192.168.178.1"
    size       = "100G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "qwen3"
  },
  "paperless_ngx" = {
    vmid       = 206
    target_node = "hp-server-balthasar" 
    hostname   = "paperless-ngx"
    ip         = "192.168.178.86/24"
    cpu        = 2
    memory     = 4096
    gw         = "192.168.178.1"
    size       = "20G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "paperless"
  },
    "finance_stack" = {
    vmid       = 207
    target_node = "hp-server-balthasar" 
    hostname   = "ActualBudget"
    ip         = "192.168.178.87/24"
    cpu        = 2
    memory     = 4096
    gw         = "192.168.178.1"
    size       = "10G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "actualbudget"   # Proxmox normalisiert Tags klein -> sonst Dauer-Drift
    },
  "jellyfin" = {
    vmid       = 208
    target_node = "hp-server-balthasar"
    hostname   = "jellyfin"
    ip         = "192.168.178.88/24"
    cpu        = 4
    memory     = 4096
    gw         = "192.168.178.1"
    size       = "100G"
    storage    = "local-lvm"
    nameserver = "1.1.1.1"
    tags       = "jellyfin"
  }
}