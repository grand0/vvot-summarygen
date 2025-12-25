# Домашняя работа 2. Генератор конспектов лекций

## Развёртывание
```bash
export YC_TOKEN=$(yc iam create-token)
terraform init
terraform apply
```

## Архитектура

<img width="400" src="docs/schema.png" alt="Схема (docs/schema.png)">

### Используемые ресурсы:
- API Gateway
- Cloud Functions
- Container Registry
- Serverless Containers
- Managed Service for YDB
- Message Queue
- Object Storage
- SpeechKit
