# Variables
variable "cloud_id" {
  type        = string
  description = "Yandex Cloud ID"
}

variable "folder_id" {
  type        = string
  description = "Yandex Cloud Folder ID"
}

variable "zone" {
  description = "Availability zone"
  type        = string
  default     = "ru-central1"
}

variable "prefix" {
  description = "Resources prefix"
  type = string
  default = "vvot00-summarygen"
}

variable "data_expiration_days" {
  description = "Number of days after object creation when it will be deleted (for temporary data, like audio and pdfs)"
  type = number
  default = 1
}

# Terraform Setup
terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    yandex = {
      source = "yandex-cloud/yandex"
    }
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 3.0"
    }
  }
}

provider "yandex" {
  cloud_id  = var.cloud_id
  folder_id = var.folder_id
  zone      = var.zone
}


provider "docker" {}

# Service Account
resource "yandex_iam_service_account" "sa_worker" {
  name = "${var.prefix}-worker"
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_functions_role" {
  folder_id = var.folder_id
  role      = "functions.admin"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_storage_role" {
  folder_id = var.folder_id
  role      = "storage.admin"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_ymq_role" {
  folder_id = var.folder_id
  role      = "ymq.admin"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_ydb_role" {
  folder_id = var.folder_id
  role      = "ydb.admin"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_api_role" {
  folder_id = var.folder_id
  role      = "api-gateway.admin"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_containers_role" {
  folder_id = var.folder_id
  role      = "serverless-containers.admin"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_puller_role" {
  folder_id = var.folder_id
  role      = "container-registry.images.puller"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_ai_speechkit_stt_role" {
  folder_id = var.folder_id
  role      = "ai.speechkit-stt.user"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_resourcemanager_folder_iam_binding" "iam_ai_lm_role" {
  folder_id = var.folder_id
  role      = "ai.languageModels.user"
  members   = ["serviceAccount:${yandex_iam_service_account.sa_worker.id}"]
}

resource "yandex_iam_service_account_static_access_key" "sa_static_key" {
  service_account_id = yandex_iam_service_account.sa_worker.id
  description        = "s3, ydb capabilities"
}

resource "yandex_iam_service_account_api_key" "sa_api_key" {
  service_account_id = yandex_iam_service_account.sa_worker.id
  description = "ai capabilities"
  scopes = ["yc.ai.speechkitStt.execute", "yc.ai.languageModels.execute"]
}

# Storage Bucket
resource "yandex_storage_bucket" "website_bucket" {
  bucket = "${var.prefix}-website-bucket"
  acl = "public-read"
  max_size = 268435456
  force_destroy = true
  folder_id = var.folder_id
  
  website {
    index_document = "index.html"
    error_document = "error.html"
  }
}

resource "yandex_storage_bucket" "data_bucket" {
  bucket   = "${var.prefix}-data-bucket"
  max_size = 1073741824
  force_destroy = true
  folder_id = var.folder_id
  
  lifecycle_rule {
    id = "cleanup"
    enabled = true
    expiration {
      days = var.data_expiration_days
    }
  }
}

# DB
resource "yandex_ydb_database_serverless" "db" {
  name = "${var.prefix}-db"
  serverless_database {
    storage_size_limit = 2
  }
}

resource "time_sleep" "db_creation_delay" {
  depends_on = [yandex_ydb_database_serverless.db]

  create_duration = "15s"
}

provider "aws" {
  region = var.zone
  endpoints {
    dynamodb = yandex_ydb_database_serverless.db.document_api_endpoint
  }
  
  access_key = yandex_iam_service_account_static_access_key.sa_static_key.access_key
  secret_key = yandex_iam_service_account_static_access_key.sa_static_key.secret_key

  skip_credentials_validation = true
  skip_metadata_api_check = true
  skip_region_validation = true
  skip_requesting_account_id = true
}

resource "aws_dynamodb_table" "tasks_table" {
  depends_on = [ 
    yandex_resourcemanager_folder_iam_binding.iam_ydb_role,
    time_sleep.db_creation_delay
  ]
  
  name = "tasks"
  billing_mode = "PAY_PER_REQUEST"
  hash_key = "id"
  
  attribute {
    name = "id"
    type = "S"
  }
}

# Message Queue
resource "yandex_message_queue" "queue" {
  depends_on = [ 
    yandex_resourcemanager_folder_iam_binding.iam_ymq_role
  ]
  
  name       = "${var.prefix}-queue"
  access_key = yandex_iam_service_account_static_access_key.sa_static_key.access_key
  secret_key = yandex_iam_service_account_static_access_key.sa_static_key.secret_key
}

# Cloud Function
locals {
  func_validation_archive_name = "func_validation.zip"
}

resource "null_resource" "func_validation_code_archive" {
  provisioner "local-exec" {
    command = "zip -jr ${local.func_validation_archive_name} ./functions/validation"
  }
}

resource "yandex_function" "validation_function" {
  depends_on = [
    null_resource.func_validation_code_archive,
    yandex_resourcemanager_folder_iam_binding.iam_functions_role
  ]

  name               = "${var.prefix}-validation-function"
  entrypoint         = "main.handler"
  memory             = "128"
  runtime            = "python312"
  execution_timeout  = "90"
  user_hash          = timestamp()
  service_account_id = yandex_iam_service_account.sa_worker.id
  environment = {
    YC_SA_ACCESS_KEY = yandex_iam_service_account_static_access_key.sa_static_key.access_key
    YC_SA_SECRET_KEY = yandex_iam_service_account_static_access_key.sa_static_key.secret_key
    YC_ZONE                   = var.zone
    YC_YDB_DOCAPI_URL                 = yandex_ydb_database_serverless.db.document_api_endpoint
    TASKS_TABLE_NAME             = aws_dynamodb_table.tasks_table.name
    YC_YMQ_URL              = yandex_message_queue.queue.id
  }
  content {
    zip_filename = local.func_validation_archive_name
  }
}

# Docker Image
resource "yandex_container_registry" "registry" {
  name = "${var.prefix}-registry"
}

resource "yandex_container_repository" "repository" {
  name = "${yandex_container_registry.registry.id}/${var.prefix}-convert-worker"
}

resource "null_resource" "docker_image_push" {
  triggers = {
    registry_id = yandex_container_registry.registry.id
    image_name  = "${var.prefix}-convert-worker"
  }
  
  provisioner "local-exec" {
    command = <<EOF
echo "$YC_TOKEN" | docker login \
  --username iam \
  --password-stdin \
  cr.yandex
docker build ./convert-worker \
  -t cr.yandex/${self.triggers.registry_id}/${self.triggers.image_name}
docker push cr.yandex/${self.triggers.registry_id}/${self.triggers.image_name}
EOF
  }
  
  provisioner "local-exec" {
    when = destroy
    command = <<EOF
yc container image list \
  --registry-id ${self.triggers.registry_id} \
  --format json \
| jq -r '.[].id' \
| xargs -r -n1 yc container image delete
    EOF
  }
  
  depends_on = [ 
    yandex_container_repository.repository
  ]
}

# Serverless Container
resource "yandex_serverless_container" "conversion_container" {
  name = "${var.prefix}-conversion-container"
  memory = 2048
  cores = 2
  execution_timeout = "60s"
  service_account_id = yandex_iam_service_account.sa_worker.id
  
  image {
    url = "cr.yandex/${yandex_container_registry.registry.id}/${var.prefix}-convert-worker"
    environment = {
      YC_SA_ACCESS_KEY = yandex_iam_service_account_static_access_key.sa_static_key.access_key
      YC_SA_SECRET_KEY = yandex_iam_service_account_static_access_key.sa_static_key.secret_key
      YC_SA_API_KEY = yandex_iam_service_account_api_key.sa_api_key.secret_key
      YC_FOLDER_ID = var.folder_id
      YC_ZONE = var.zone
      YC_BUCKET = yandex_storage_bucket.data_bucket.bucket
      YC_YMQ_URL = yandex_message_queue.queue.id
      YC_YDB_DOCAPI_URL = yandex_ydb_database_serverless.db.document_api_endpoint
      TASKS_TABLE_NAME = aws_dynamodb_table.tasks_table.name
    }
  }
  
  depends_on = [ 
    null_resource.docker_image_push,
    yandex_resourcemanager_folder_iam_binding.iam_puller_role
  ]
}

resource "yandex_function_trigger" "conversion_container_trigger" {
  depends_on = [ 
    yandex_resourcemanager_folder_iam_binding.iam_functions_role,
    yandex_resourcemanager_folder_iam_binding.iam_containers_role
  ]
  
  name = "${var.prefix}-conversion-msg-trigger"
  container {
    id = yandex_serverless_container.conversion_container.id
    service_account_id = yandex_iam_service_account.sa_worker.id
  }
  message_queue {
    batch_cutoff       = 0
    queue_id           = yandex_message_queue.queue.arn
    service_account_id = yandex_iam_service_account.sa_worker.id
    batch_size         = 1
  }
}

# API Gateway
resource "yandex_api_gateway" "api_gateway" {
  name = "${var.prefix}-api"
  variables = {
    service_account_id = yandex_iam_service_account.sa_worker.id
    function_id = yandex_function.validation_function.id
    database_url = yandex_ydb_database_serverless.db.database_path
    table_name = aws_dynamodb_table.tasks_table.name
    bucket = yandex_storage_bucket.data_bucket.bucket
  }
  spec = file("${path.module}/api.yaml")
}

# Webpages
resource "yandex_storage_object" "website_pages" {
  for_each = toset(["index.html", "tasks.html", "error.html"])
  
  bucket = yandex_storage_bucket.website_bucket.bucket
  key = each.key
  content_type = "text/html"
  content = replace(
    file("${path.module}/webpages/${each.key}"),
    "{{BASE_URL}}",
    "https://${yandex_api_gateway.api_gateway.domain}"
  )
}

# Outputs
output "website_url" {
  description = "Website URL"
  value = "https://${yandex_storage_bucket.website_bucket.bucket}.website.yandexcloud.net"
}
