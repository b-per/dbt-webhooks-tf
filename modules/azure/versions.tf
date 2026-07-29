terraform {
  required_version = ">= 1.0"
  required_providers {
    # Upper bound is load-bearing, not caution: this module is written against
    # the azurerm 4.x schema (azurerm_storage_blob takes storage_account_name +
    # storage_container_name, azurerm_storage_container takes
    # storage_account_id). 5.x replaced those with storage_container_id, so an
    # unbounded ">= 4.0" resolves to a provider this code does not validate
    # against. Migrating to 5.x is separate work.
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.0, < 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.0, < 3.0"
    }
    null = {
      source  = "hashicorp/null"
      version = ">= 3.0, < 4.0"
    }
    time = {
      source  = "hashicorp/time"
      version = ">= 0.9, < 1.0"
    }
  }
}
