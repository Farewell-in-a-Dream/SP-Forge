#pragma once
#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "GameFramework/PlayerInput.h"
#include "SPCheckCommandlet.generated.h"

UCLASS()
class USPProbeInput : public UPlayerInput
{
    GENERATED_BODY()
public:
    void SetTestKey(FKey Key, bool Down){GetKeyStateMap().FindOrAdd(Key).bDown=Down;}
};
UCLASS()
class USPCheckCommandlet : public UCommandlet
{
    GENERATED_BODY()
public:
    USPCheckCommandlet();
    virtual int32 Main(const FString& Params) override;
};
