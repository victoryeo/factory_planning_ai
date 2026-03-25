# Product Requirements Document (PRD): AI-Powered Planning Software for Noodle Factory

## 1. Overview

**Project Name:** Noodle Factory Planning  
**Objective:** To provide a high-efficiency factory orchestration platform that leverages **AI Planning Agents** and **AI Chatbots** to remove the friction of batch scheduling, inventory management, and floor communication.  
**Value Proposition:** The platform acts as an automated **Production Lead**, helping factory owners optimize throughput by intelligently pairing machine availability with raw ingredient stocks.

---

## 2. Features

### 2.1 Core Functionality

- **Secure Authentication:** Role-based access control (Admin, Floor Operator, Supplier) via email or OAuth2 (Google/Apple).
- **Machine Management:** Digital twin setup tracking every machine in the line (Mixers, Steamers, Dryers, Packaging).
- **Inventory Engine:** Real-time tracking of raw materials (Flour, Alkaline water, Oils, Seasoning) with automated low-stock triggers.
- **Real-Time Floor Chat:** Instant messaging between operators and the AI Agent with integrated machine status indicators (Idle/Running/Fault).

### 2.2 AI Enhancements

- **AI "Floor Manager" Chatbot:**
  - **Interactive Batch Setup:** Replaces static forms with a natural language interview to define batch size, noodle type (e.g., Ramen vs. Udon), and priority.
  - **Troubleshooting Assistant:** Generates instant "Fix-it" guides by analyzing machine error codes against digitized manuals and past maintenance logs.
  - **Compliance & Safety:** A 24/7 assistant to log safety checks and flag hygiene or protocol violations.
- **AI Planning Agent:**
  - **Dynamic Production Orchestration:** Continuously recalculates the "Production Queue" based on real-time machine health and ingredient expiration dates.
  - **Resource Coordinator:** Automatically suggests the optimal "Mixing-to-Drying" sequence to minimize machine idle time and energy consumption.
  - **Waste Prevention:** Identifies potential bottlenecks (e.g., "Packaging speed cannot match Mixer output") and suggests preemptive adjustments.

---

## 3. Architecture

The platform follows a **Microservices Architecture** to ensure that compute-intensive AI planning logic does not interfere with the low-latency requirements of machine sensor data.

### 3.1 Service Breakdown

| Service               | Responsibility                                                                     |
| :-------------------- | :--------------------------------------------------------------------------------- |
| **Asset Service**     | Manages Auth (JWT), Digital Twins for Machines, and Inventory metadata.            |
| **Inventory Service** | Manages real-time stock levels, SKU tracking, and "Ingredient-to-Batch" logic.     |
| **AI Engine Service** | Interfaces with LLMs (e.g., Qwen Flash) for chatbot responses and troubleshooting. |
| **Planning Service**  | **LangGraph-based** orchestration for production scheduling and "what-if" logic.   |
| **IoT Gateway**       | WebSocket-based service for real-time telemetry routing from machines.             |

### 3.2 Data Strategy

- **Primary DB:** PostgreSQL (**Supabase**) for relational data (Batch history, Machine logs, User roles).
- **Vector DB:** Pinecone or Milvus for storing "Machine Manuals" and "Maintenance History" to enable semantic troubleshooting.
- **Cache:** Redis for session data and real-time machine telemetry state.
- **Message Queue:** RabbitMQ or Kafka for **Asynchronous Communication** between the AI Planner and core services.

---

## 4. Deployment

To maintain high availability and support rapid iteration of AI models, the infrastructure utilizes a modern **DevOps** stack.

- **Containerization:** All services are packaged as Docker containers.
- **Orchestration:** Managed Kubernetes with **KEDA** for event-driven autoscaling based on production queue length.
- **CI/CD & Progressive Delivery:**
  - **Automated Pipelines:** Fully automated testing and deployment for every service.
  - **Argo Rollouts:** Implementation of **Canary Deployments** to safely test new AI Planning logic on a single production line before a full release.
- **Observability:** Integrated logging (Prometheus/Grafana) to track AI inference latency and production throughput.
