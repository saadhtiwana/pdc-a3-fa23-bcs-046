#!/bin/bash
# Creates the two EC2 machines and installs k3s on them. Needs a logged-in aws command.
#   bash aws-up.sh            prints the Elastic IP of the master at the end
set -euo pipefail
export AWS_PAGER="" AWS_REGION="${AWS_REGION:-us-east-1}"
N=pdc-fa23-bcs-046
KEY="$HOME/.ssh/$N.pem"
MY_IP="$(curl -fsS https://checkip.amazonaws.com)/32"

if [ -n "$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$N-*" "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[].Instances[].InstanceId' --output text)" ]; then
  echo "The machines already exist."; exit 1
fi

[ -e "$KEY" ] && { echo "$KEY already exists; move it away first."; exit 1; }
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
AMI=$(aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id --query Parameter.Value --output text)

(umask 077; aws ec2 create-key-pair --key-name $N --query KeyMaterial --output text > "$KEY")
SG=$(aws ec2 create-security-group --group-name $N --description "PDC assignment 3" --vpc-id "$VPC" --query GroupId --output text)
for port in 22 8000; do aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port $port --cidr "$MY_IP" >/dev/null; done
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 6443 --cidr 0.0.0.0/0 >/dev/null
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol=-1 --source-group "$SG" >/dev/null

machine() {
  aws ec2 run-instances --image-id "$AMI" --instance-type t3.medium --key-name $N --security-group-ids "$SG" \
    --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=16,VolumeType=gp3}' \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$1}]" --query 'Instances[0].InstanceId' --output text
}
MASTER=$(machine $N-master); WORKER=$(machine $N-worker)
aws ec2 wait instance-status-ok --instance-ids "$MASTER" "$WORKER"
ADDRESS=$(aws ec2 allocate-address --domain vpc --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=$N}]" --query AllocationId --output text)
aws ec2 associate-address --instance-id "$MASTER" --allocation-id "$ADDRESS" >/dev/null

ask() { aws ec2 describe-instances --instance-ids "$1" --query "Reservations[0].Instances[0].$2" --output text; }
on() { ssh -i "$KEY" -o StrictHostKeyChecking=accept-new "ubuntu@$1" "$2"; }
IP=$(ask "$MASTER" PublicIpAddress)
on "$IP" "curl -sfL https://get.k3s.io | sh -s - server --node-name $N-master"
TOKEN=$(on "$IP" "sudo cat /var/lib/rancher/k3s/server/node-token")
on "$(ask "$WORKER" PublicIpAddress)" "curl -sfL https://get.k3s.io | K3S_URL=https://$(ask "$MASTER" PrivateIpAddress):6443 K3S_TOKEN=$TOKEN sh -s - agent --node-name $N-worker"
sleep 15
on "$IP" "sudo k3s kubectl get nodes -o wide"
echo "Master: $IP   key: $KEY   region: $AWS_REGION"
