terraform {
  required_providers {
    proxmox = {
      source = "telmate/proxmox"
      version = "3.0.2-rc10"
    }
  }
  backend "s3" {
    bucket                      = "melchior-s3-vault"
    key                         = "terraform.tfstate"
    region                      = "nl-ams"
    endpoints                   = { s3 = "https://s3.nl-ams.scw.cloud" }
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
  }
}

provider "proxmox" {
  pm_api_url          = var.proxmox_api_url
  pm_api_token_id     = var.proxmox_api_token_id
  pm_api_token_secret = var.proxmox_api_token_secret
  pm_tls_insecure     = true
}


resource "proxmox_vm_qemu" "vms" {
  for_each = var.vm_configs
  name        = each.value.name
  target_node = each.value.target_node
  vmid        = each.value.vmid
  clone       = each.value.clone
  tags        = each.value.tags

  agent   = 1
  os_type = "cloud-init"
  # Ohne expliziten Wert plant der Provider true -> null (VM startet nach
  # Node-Reboot nicht mehr von selbst).
  start_at_node_boot = true
  memory  = each.value.memory
  scsihw  = "virtio-scsi-pci"

  cpu {
    cores   = each.value.cores
    sockets = 1
    type    = "host"
  }

  disk {
    slot    = "scsi0"
    size    = each.value.disk_size
    type    = "disk"
    storage = each.value.storage
    discard = "1"
  }

  disk {
    slot    = "ide2"
    type    = "cloudinit"
    storage = each.value.storage
  }

  network {
    id       = 0
    model    = "virtio"
    bridge   = "vmbr0"
    # Ohne diesen Schalter greift die Gast-Firewall an der Karte nicht
    firewall = true
  }

  serial {
    id   = 0
    type = "socket"
  }

  vga {
    type = "serial0"
  }

  timeouts {
    create = "5m"
  }

  boot = "order=scsi0"
  ipconfig0 = "ip=${each.value.ip},gw=${each.value.gw}"
  ciuser    = "root"
  sshkeys   = var.ssh_public_key

  # telmate/proxmox 3.0.2-rc07 ordnet disk-Bloecke positional zu. Im State liegt
  # ide2 (cloudinit) vor scsi0, im Code umgekehrt. Der Provider plant deshalb, die
  # beiden Disks zu tauschen - das wuerde die Systemplatte der VM ueberschreiben.
  # Bis Provider/State sauber sind: Disks nicht anfassen.
  # startup_shutdown taucht nur als Provider-Drift auf, wird hier nie gesetzt.
  # vm_state: ab 3.0.2-rc08 plant der Provider "running" -> null. Den Ein/Aus-
  # Zustand der VMs soll Terraform nicht verwalten, also keinen Neustart riskieren.
  lifecycle {
    ignore_changes = [disk, startup_shutdown, sshkeys, vm_state]
  }
}


resource "proxmox_lxc" "containers" {
  for_each = var.lxc_configs

  target_node = each.value.target_node
  vmid        = each.value.vmid
  hostname    = each.value.hostname
  ostemplate  = coalesce(each.value.template, var.default_lxc_template)
  tags        = each.value.tags
  
  ssh_public_keys = var.ssh_public_key
  unprivileged    = true
  start           = true
  onboot          = true

  cores  = each.value.cpu
  memory = each.value.memory

  rootfs {
    storage = each.value.storage
    size    = each.value.size
  }

  nameserver = each.value.nameserver

  network {
    name     = "eth0"
    bridge   = "vmbr0"
    ip       = each.value.ip
    gw       = each.value.gw
    firewall = true
  }

  features {
    nesting = true
  }

  # ssh_public_keys ist im Provider ForceNew: ein neuer Schluessel in Vault
  # wuerde sonst JEDEN Container loeschen und neu anlegen. Der Schluessel wird
  # nur beim Anlegen gebraucht, danach verwaltet ihn Ansible (ssh_access).
  lifecycle {
    ignore_changes = [ssh_public_keys]
  }
}