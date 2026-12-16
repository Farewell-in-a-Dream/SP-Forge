#pragma once
#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "SPPanelCommandlet.generated.h"

UCLASS()
class USPPanelCommandlet : public UCommandlet
{
    GENERATED_BODY()
public:
    USPPanelCommandlet();
    virtual int32 Main(const FString& Params) override;
};
