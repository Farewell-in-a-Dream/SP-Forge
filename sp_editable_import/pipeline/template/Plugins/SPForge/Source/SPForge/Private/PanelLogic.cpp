#include "K2Node_CustomEvent.h"
#include "Animation/AnimInstance.h"
#include "K2Node_Self.h"
#include "K2Node_MakeArray.h"
#include "SPSettings.h"
#include "Components/Image.h"
#include "K2Node_LoadAsset.h"
#include "Engine/Texture2D.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "K2Node_ClassDynamicCast.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "GameFramework/SaveGame.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Kismet2/KismetEditorUtilities.h"
namespace SPF { bool Save(UObject* Obj); }

#include "Blueprint/SlateBlueprintLibrary.h"
#include "Animation/SkeletalMeshActor.h"
#include "GameFramework/Pawn.h"
#include "Engine/SkeletalMesh.h"
#include "Kismet/GameplayStatics.h"
#include "Kismet/KismetArrayLibrary.h"
#include "Kismet/KismetStringLibrary.h"
#include "Kismet/KismetTextLibrary.h"
#include "K2Node_CallArrayFunction.h"
#include "K2Node_FunctionEntry.h"
#include "K2Node_GetArrayItem.h"
#include "K2Node_DynamicCast.h"
#include "Blueprint/WidgetLayoutLibrary.h"
#include "Blueprint/UserWidget.h"
#include "Components/CheckBox.h"
#include "Components/SceneComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/Slider.h"
#include "Components/TextBlock.h"
#include "EdGraph/EdGraph.h"
#include "EdGraphSchema_K2.h"
#include "GameFramework/PlayerController.h"
#include "K2Node_CallFunction.h"
#include "K2Node_Event.h"
#include "K2Node_ExecutionSequence.h"
#include "K2Node_IfThenElse.h"
#include "K2Node_VariableGet.h"
#include "K2Node_VariableSet.h"
#include "Kismet/KismetMathLibrary.h"
#include "Kismet/KismetSystemLibrary.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "UObject/UnrealType.h"
#include "WidgetBlueprint.h"

namespace
{
const FName TargetMesh(TEXT("TargetMesh"));
const FName Panel(TEXT("CloakPanel"));
const FName CloseRequested(TEXT("bCloseRequested"));
const FName F8WasDown(TEXT("bSPF8WasDown"));
const FName CursorController(TEXT("SPCursorController"));
const FName SavedMouseVisible(TEXT("bSPSavedMouseVisible"));
const FName ShowMouseCursor(TEXT("bShowMouseCursor"));

void AddVariable(UBlueprint* BP, FName Name, UClass* ObjectClass = nullptr, bool bPublic = false)
{
    FEdGraphPinType Type;
    Type.PinCategory = ObjectClass ? UEdGraphSchema_K2::PC_Object : UEdGraphSchema_K2::PC_Boolean;
    Type.PinSubCategoryObject = ObjectClass;
    const int32 Existing = FBlueprintEditorUtils::FindNewVariableIndex(BP, Name);
    if (Existing == INDEX_NONE)
    {
        const bool bAdded = FBlueprintEditorUtils::AddMemberVariable(BP, Name, Type);
        checkf(bAdded, TEXT("Unable to add panel variable %s"), *Name.ToString());
    }

    FBPVariableDescription& Desc = BP->NewVariables[FBlueprintEditorUtils::FindNewVariableIndex(BP, Name)];
    Desc.PropertyFlags |= CPF_Transient | CPF_BlueprintVisible;
    Desc.PropertyFlags &= ~CPF_BlueprintReadOnly;
    if (bPublic)
    {
        Desc.PropertyFlags |= CPF_Edit | CPF_ExposeOnSpawn;
        Desc.PropertyFlags &= ~CPF_DisableEditOnInstance;
        Desc.SetMetaData(FBlueprintMetadata::MD_ExposeOnSpawn, TEXT("true"));
    }
    else
    {
        Desc.PropertyFlags &= ~CPF_Edit;
        Desc.SetMetaData(FBlueprintMetadata::MD_Private, TEXT("true"));
    }
}

class FPanelGraph
{
public:
    explicit FPanelGraph(UEdGraph* InGraph)
        : Graph(InGraph), Schema(GetDefault<UEdGraphSchema_K2>()),
          CursorProperty(FindFProperty<FBoolProperty>(APlayerController::StaticClass(), ShowMouseCursor))
    {
        check(CursorProperty);
        for (const UEdGraphNode* Node : Graph->Nodes)
        {
            OriginX = FMath::Max(OriginX, Node->NodePosX + 640);
        }
    }

    UEdGraphPin* Event(FName Name, int32 Row)
    {
        UK2Node_Event* Node = nullptr;
        for (UEdGraphNode* Candidate : Graph->Nodes)
        {
            UK2Node_Event* Existing = Cast<UK2Node_Event>(Candidate);
            if (Existing && Existing->bOverrideFunction && Existing->EventReference.GetMemberName() == Name)
            {
                Node = Existing;
                break;
            }
        }
        if (!Node)
        {
            Node = NewObject<UK2Node_Event>(Graph);
            Node->bOverrideFunction = true;
            Node->EventReference.SetExternalMember(Name, UUserWidget::StaticClass());
            FinishNode(Node, 0, Row);
        }
        Node->SetEnabledState(ENodeEnabledState::Enabled);

        UEdGraphPin* Out = Node->GetThenPin();
        if (Out->LinkedTo.Num() == 0)
        {
            Node->NodePosX = OriginX;
            Node->NodePosY = Row * 200;
            return Out;
        }

        UEdGraphPin* ExistingContinuation = Out->LinkedTo[0];
        Out->BreakLinkTo(ExistingContinuation);
        UK2Node_ExecutionSequence* SequenceNode = Sequence(Out, 1, Row);
        Link(SequenceNode->GetThenPinGivenIndex(0), ExistingContinuation);
        return SequenceNode->GetThenPinGivenIndex(1);
    }

    UK2Node_CallFunction* Call(UClass* Class, FName Name, int32 Col, int32 Row, UEdGraphPin* Target = nullptr)
    {
        UFunction* Function = Class->FindFunctionByName(Name);
        checkf(Function, TEXT("Unable to find %s.%s"), *Class->GetName(), *Name.ToString());
        UK2Node_CallFunction* Node = NewObject<UK2Node_CallFunction>(Graph);
        Node->SetFromFunction(Function);
        FinishNode(Node, Col, Row);
        if (Target)
        {
            Link(Target, Node->FindPinChecked(UEdGraphSchema_K2::PN_Self));
        }
        return Node;
    }

    UK2Node_CallArrayFunction* Array(FName Name,UEdGraphPin* Items,int X,int Y){
        auto* N=NewObject<UK2Node_CallArrayFunction>(Graph);
        N->SetFromFunction(UKismetArrayLibrary::StaticClass()->FindFunctionByName(Name));FinishNode(N,X,Y);
        Link(Items,N->GetTargetArrayPin());return N;
    }
    UEdGraphPin* At(UEdGraphPin* Items,UEdGraphPin* Index,int X,int Y){
        auto* N=NewObject<UK2Node_GetArrayItem>(Graph);FinishNode(N,X,Y);
        Link(Items,N->GetTargetArrayPin());if(Index)Link(Index,N->GetIndexPin());return N->GetResultPin();
    }
    UEdGraphPin* WriteMember(UEdGraphPin* ExecPin,UEdGraphPin* Target,UClass* Owner,FName Name,int X,int Y,const TCHAR* Literal){
        auto* N=NewObject<UK2Node_VariableSet>(Graph);
        auto* Prop=FindFProperty<FProperty>(Owner,Name);
        checkf(Prop,TEXT("Unable to find %s.%s"),*Owner->GetName(),*Name.ToString());
        N->SetFromProperty(Prop,false,Owner);
        FinishNode(N,X,Y);
        Link(ExecPin,N->GetExecPin());
        Link(Target,N->FindPinChecked(UEdGraphSchema_K2::PN_Self));
        Default(N,Name,Literal);
        return N->GetThenPin();
    }
    UEdGraphPin* SameSlots(UEdGraphPin* Mesh,const TArray<FString>& Names,int X,int Y){
        auto* Actual=Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialSlotNames"),X,Y,Mesh);
        auto* Compare=Array(TEXT("Array_Identical"),Actual->GetReturnValuePin(),X+2,Y);
        auto* Expected=NewObject<UK2Node_MakeArray>(Graph);
        Expected->NumInputs=Names.Num();FinishNode(Expected,X,Y+1);
        auto* Output=Expected->FindPinChecked(Expected->GetOutputPinName(),EGPD_Output);
        Link(Output,Compare->FindPinChecked(TEXT("ArrayB")));
        int32 Index=0;
        for(auto* Pin:Expected->Pins)if(Pin->Direction==EGPD_Input){
            check(Pin->PinType.PinCategory==UEdGraphSchema_K2::PC_Name);
            Schema->TrySetDefaultValue(*Pin,Names[Index++]);
        }
        check(Index==Names.Num());
        return Compare->GetReturnValuePin();
    }
    UK2Node_DynamicCast* AsMesh(UEdGraphPin* ExecPin,UEdGraphPin* Value,int X,int Y,UClass* Class=USkeletalMeshComponent::StaticClass()){
        auto* N=NewObject<UK2Node_DynamicCast>(Graph);N->TargetType=Class;
        FinishNode(N,X,Y);N->SetPurity(false);Link(ExecPin,N->GetExecPin());Link(Value,N->GetCastSourcePin());return N;
    }
    UK2Node_DynamicCast* AsWidgetClass(UEdGraphPin* ExecPin,UEdGraphPin* Value,int X,int Y){
        auto* N=NewObject<UK2Node_ClassDynamicCast>(Graph);N->TargetType=UUserWidget::StaticClass();
        FinishNode(N,X,Y);N->SetPurity(false);Link(ExecPin,N->GetExecPin());Link(Value,N->GetCastSourcePin());return N;
    }
    UEdGraphPin* External(UEdGraphPin* In,UEdGraphPin* Obj,UClass* Class,FName Key,UEdGraphPin* Value,int X,int Y,const TCHAR* Lit=nullptr){
        auto* Prop=FindFProperty<FProperty>(Class,Key);check(Prop);
        auto* N=NewObject<UK2Node_VariableSet>(Graph);N->SetFromProperty(Prop,false,Class);FinishNode(N,X,Y);
        Link(Obj,N->FindPinChecked(UEdGraphSchema_K2::PN_Self));
        if(Value)Link(Value,N->FindPinChecked(Key,EGPD_Input));else Default(N,Key,Lit);return Run(In,N);
    }
    UEdGraphPin* Invoke(UEdGraphPin* Start,FName Name,int X,int Y){
        auto* N=NewObject<UK2Node_CallFunction>(Graph);N->FunctionReference.SetSelfMember(Name);FinishNode(N,X,Y);return Run(Start,N);
    }
    void LoadBackground(UEdGraphPin* Start, const FString& Path)
    {
        // Kept off the animation host and widget defaults. The first open schedules a
        // single request. Only the widget's own image brush retains the texture.
        auto* First=Branch(Start,Get(TEXT("bSPArtRequested"),22,-32),23,-31);
        auto* Mark=Set(First->GetElsePin(),TEXT("bSPArtRequested"),24,-31,nullptr,TEXT("true"));
        auto* Make=Call(UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftObjectPath"),23,-28);
        Default(Make,TEXT("PathString"),*Path);
        auto* Soft=Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftObjPathToSoftObjRef"),24,-28);
        Link(Make->GetReturnValuePin(),Soft->FindPinChecked(TEXT("SoftObjectPath")));
        auto* Request=NewObject<UK2Node_LoadAsset>(Graph);
        FinishNode(Request,25,-31);
        Link(Mark,Request->FindPinChecked(UEdGraphSchema_K2::PN_Execute));
        Link(Soft->GetReturnValuePin(),Request->FindPinChecked(TEXT("Asset"),EGPD_Input));
        auto* Cast=AsMesh(Request->FindPinChecked(UEdGraphSchema_K2::PN_Completed,EGPD_Output),
            Request->FindPinChecked(TEXT("Object"),EGPD_Output),26,-31,UTexture2D::StaticClass());
        auto* Attached=Branch(Cast->GetValidCastPin(),Call(UUserWidget::StaticClass(),TEXT("IsInViewport"),26,-29)->GetReturnValuePin(),27,-31);
        auto* Img=Get(TEXT("SPPanelBackground"),28,-28);
        auto* Alive=Branch(Attached->GetThenPin(),Valid(Img,28,-29),29,-31);
        auto* Apply=Call(UImage::StaticClass(),TEXT("SetBrushFromTexture"),30,-31,Img);
        Link(Cast->GetCastResultPin(),Apply->FindPinChecked(TEXT("Texture")));
        Default(Apply,TEXT("bMatchSize"),TEXT("true"));
        auto* Reveal=Call(UWidget::StaticClass(),TEXT("SetVisibility"),31,-31,Img);
        Default(Reveal,TEXT("InVisibility"),TEXT("HitTestInvisible"));
        Run(Run(Alive->GetThenPin(),Apply),Reveal);
    }

    UEdGraphPin* Get(FName Name, int32 Col, int32 Row)
    {
        UK2Node_VariableGet* Node = NewObject<UK2Node_VariableGet>(Graph);
        Node->VariableReference.SetSelfMember(Name);
        FinishNode(Node, Col, Row);
        return Node->FindPinChecked(Name, EGPD_Output);
    }

    UEdGraphPin* Read(UEdGraphPin* Obj,UClass* Class,FName Key,int X,int Y){
        auto* Prop=FindFProperty<FProperty>(Class,Key);check(Prop);
        auto* N=NewObject<UK2Node_VariableGet>(Graph);N->SetFromProperty(Prop,false,Class);FinishNode(N,X,Y);
        Link(Obj,N->FindPinChecked(UEdGraphSchema_K2::PN_Self));return N->FindPinChecked(Key,EGPD_Output);
    }
    UEdGraphPin* GetMouse(UEdGraphPin* Controller, int32 Col, int32 Row)
    {
        UK2Node_VariableGet* Node = NewObject<UK2Node_VariableGet>(Graph);
        Node->SetFromProperty(CursorProperty, false, APlayerController::StaticClass());
        FinishNode(Node, Col, Row);
        Link(Controller, Node->FindPinChecked(UEdGraphSchema_K2::PN_Self));
        return Node->FindPinChecked(ShowMouseCursor, EGPD_Output);
    }

    UEdGraphPin* Set(UEdGraphPin* Start, FName Name, int32 Col, int32 Row,
        UEdGraphPin* Value = nullptr, const TCHAR* Literal = nullptr, UEdGraphPin* Controller = nullptr)
    {
        UK2Node_VariableSet* Node = NewObject<UK2Node_VariableSet>(Graph);
        if (Controller)
        {
            Node->SetFromProperty(CursorProperty, false, APlayerController::StaticClass());
        }
        else
        {
            Node->VariableReference.SetSelfMember(Name);
        }
        FinishNode(Node, Col, Row);
        if (Controller)
        {
            Link(Controller, Node->FindPinChecked(UEdGraphSchema_K2::PN_Self));
        }
        if (Value)
        {
            Link(Value, Node->FindPinChecked(Name, EGPD_Input));
        }
        else if (Literal)
        {
            Default(Node, Name, Literal);
        }
        return Run(Start, Node);
    }

    UEdGraphPin* Valid(UEdGraphPin* Object, int32 Col, int32 Row)
    {
        UK2Node_CallFunction* Node = Call(UKismetSystemLibrary::StaticClass(), TEXT("IsValid"), Col, Row);
        Link(Object, Node->FindPinChecked(TEXT("Object")));
        return Node->GetReturnValuePin();
    }

    UEdGraphPin* Math(FName Name, UEdGraphPin* A, int32 Col, int32 Row,
        UEdGraphPin* B = nullptr, const TCHAR* LiteralB = nullptr)
    {
        UK2Node_CallFunction* Node = Call(UKismetMathLibrary::StaticClass(), Name, Col, Row);
        Link(A, Node->FindPinChecked(TEXT("A")));
        if (B)
        {
            Link(B, Node->FindPinChecked(TEXT("B")));
        }
        else if (LiteralB)
        {
            Default(Node, TEXT("B"), LiteralB);
        }
        return Node->GetReturnValuePin();
    }

    UK2Node_IfThenElse* Branch(UEdGraphPin* Start, UEdGraphPin* Condition, int32 Col, int32 Row)
    {
        UK2Node_IfThenElse* Node = NewObject<UK2Node_IfThenElse>(Graph);
        FinishNode(Node, Col, Row);
        Link(Start, Node->GetExecPin());
        Link(Condition, Node->GetConditionPin());
        return Node;
    }

    UK2Node_ExecutionSequence* Sequence(UEdGraphPin* Start, int32 Col, int32 Row)
    {
        UK2Node_ExecutionSequence* Node = NewObject<UK2Node_ExecutionSequence>(Graph);
        FinishNode(Node, Col, Row);
        Link(Start, Node->GetExecPin());
        return Node;
    }

    void Link(UEdGraphPin* Out, UEdGraphPin* In)
    {
        const bool bConnected = Schema->TryCreateConnection(Out, In);
        checkf(bConnected, TEXT("Unable to connect panel pins %s and %s"),
            *Out->PinName.ToString(), *In->PinName.ToString());
    }

    void Default(UK2Node* Node, FName PinName, const TCHAR* Value)
    {
        Schema->TrySetDefaultValue(*Node->FindPinChecked(PinName, EGPD_Input), Value, false);
    }

    void DefaultText(UK2Node* Node, FName PinName, const TCHAR* Value)
    {
        Schema->TrySetDefaultText(*Node->FindPinChecked(PinName, EGPD_Input), FText::FromString(Value), false);
    }

    UEdGraphPin* Run(UEdGraphPin* Start, UK2Node* Node)
    {
        Link(Start, Node->GetExecPin());
        return Node->GetThenPin();
    }

private:
    void FinishNode(UK2Node* Node, int32 Col, int32 Row)
    {
        Graph->AddNode(Node, false, false);
        Node->CreateNewGuid();
        Node->PostPlacedNewNode();
        Node->AllocateDefaultPins();
        Node->NodePosX = OriginX + Col * 290;
        Node->NodePosY = Row * 200;
    }

    UEdGraph* Graph;
    const UEdGraphSchema_K2* Schema;
    FBoolProperty* CursorProperty;
    int32 OriginX = 0;
};

UEdGraphPin* KeyDown(FPanelGraph& G, UEdGraphPin* Controller, const TCHAR* Key, int32 Col, int32 Row)
{
    UK2Node_CallFunction* Node = G.Call(APlayerController::StaticClass(), TEXT("IsInputKeyDown"), Col, Row, Controller);
    G.Default(Node, TEXT("Key"), *SPPhysical(Key));
    return Node->GetReturnValuePin();
}

// Gate the main key's rising edge by the exact modifier set. Track the raw
// main key while held, so releasing Alt before 1 cannot also trigger plain 1.
UEdGraphPin* Chord(FPanelGraph& G,UEdGraphPin* PC,const FString& Key,int X,int Y){
    auto* Down=KeyDown(G,PC,*Key,X,Y);
    for(const TCHAR* Mod:{TEXT("Alt"),TEXT("Ctrl"),TEXT("Shift")}){
        const FString Tail=FString(Mod)==TEXT("Ctrl") ? TEXT("Control") : Mod;
        auto* L=KeyDown(G,PC,*(TEXT("Left")+Tail),X,Y+1);
        auto* R=KeyDown(G,PC,*(TEXT("Right")+Tail),X,Y+2);
        auto* Any=G.Math(TEXT("BooleanOR"),L,X+1,Y+2,R);
        if(!SPHasMod(Key,Mod))Any=G.Math(TEXT("Not_PreBool"),Any,X+2,Y+2);
        Down=G.Math(TEXT("BooleanAND"),Down,X+3,Y,Any);X+=4;
    }
    return Down;
}
UEdGraphPin* KeyPressed(FPanelGraph& G, UEdGraphPin* Down, FName Previous, int32 Col, int32 Row)
{
    UEdGraphPin* WasUp = G.Math(TEXT("Not_PreBool"), G.Get(Previous, Col, Row), Col + 1, Row);
    return G.Math(TEXT("BooleanAND"), Down, Col + 2, Row, WasUp);
}

UEdGraphPin* SetPanelVisibility(FPanelGraph& G, UEdGraphPin* Start, UEdGraphPin* Border,
    const TCHAR* Visibility, int32 Col, int32 Row)
{
    UK2Node_CallFunction* Node = G.Call(UWidget::StaticClass(), TEXT("SetVisibility"), Col, Row, Border);
    G.Default(Node, TEXT("InVisibility"), Visibility);
    return G.Run(Start, Node);
}

UEdGraphPin* ClosePanel(FPanelGraph& G, UK2Node_ExecutionSequence* Flow, int32 Col, int32 Row)
{
    // Restore the controller that owned the cursor when the panel opened.
    UEdGraphPin* Owner = G.Get(CursorController, Col, Row + 1);
    UEdGraphPin* OwnerValid = G.Valid(Owner, Col + 1, Row + 1);
    UK2Node_IfThenElse* Restore = G.Branch(Flow->GetThenPinGivenIndex(0), OwnerValid, Col + 2, Row);
    G.Set(Restore->GetThenPin(), ShowMouseCursor, Col + 3, Row,
        G.Get(SavedMouseVisible, Col + 2, Row + 1), nullptr, Owner);

    UEdGraphPin* Cleared = G.Set(Flow->GetThenPinGivenIndex(1), CursorController, Col + 1, Row + 2);
    Cleared = G.Set(Cleared,TEXT("bIsMovingPanel"),Col,Row+4,nullptr,TEXT("false"));
    Cleared = G.Set(Cleared,TEXT("bSPDragReady"),Col+1,Row+4,nullptr,TEXT("false"));
    for(const auto& M:SPSettings().MorphControls)if(M.Mode!=TEXT("FOLLOW"))
        Cleared=G.Set(Cleared,M.Holding(),Col+2,Row+4,nullptr,TEXT("false"));
    UK2Node_ExecutionSequence* Finish = G.Sequence(Cleared, Col + 2, Row + 2);
    UEdGraphPin* Border = G.Get(Panel, Col + 2, Row + 3);
    UK2Node_IfThenElse* HasBorder = G.Branch(Finish->GetThenPinGivenIndex(0),
        G.Valid(Border, Col + 3, Row + 3), Col + 3, Row + 2);
    SetPanelVisibility(G, HasBorder->GetThenPin(), Border, TEXT("Collapsed"), Col + 4, Row + 2);
    return Finish->GetThenPinGivenIndex(1);
}

UEdGraphPin* ClearRequests(FPanelGraph& G, UEdGraphPin* Start, int32 Col, int32 Row)
{
    UEdGraphPin* Flow = Start;
    for(const auto& C:SPSettings().Controls) Flow=G.Set(Flow,C.Request,Col++,Row,nullptr,TEXT("false"));
    return G.Set(Flow, CloseRequested, Col + 1, Row, nullptr, TEXT("false"));
}

UK2Node_CallFunction* ReadCloakVisibility(const FSPControl& C, FPanelGraph& G, UEdGraphPin* Mesh, int32 Col, int32 Row)
{
    UK2Node_CallFunction* Node = G.Call(USkinnedMeshComponent::StaticClass(),
        TEXT("IsMaterialSectionShown"), Col, Row, Mesh);
    G.Default(Node, TEXT("MaterialID"), *FString::FromInt(C.Slots[0]));
    G.Default(Node, TEXT("LODIndex"), TEXT("0"));
    return Node;
}

UEdGraphPin* RefreshStatus(const FSPControl& C,FPanelGraph& G, UEdGraphPin* Start, UEdGraphPin* Mesh, UEdGraphPin* Text, int32 Col, int32 Row)
{
    if(SPSettings().Routes.Num()>1 || !C.Parents.IsEmpty()){
        // A different mesh may be the current panel owner. Show the saved intent
        // for every part and leave all mesh writes to the matching route.
        auto* S=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectText"),Col+1,Row+1);
        G.DefaultText(S,TEXT("A"),TEXT("OFF"));G.DefaultText(S,TEXT("B"),TEXT("ON"));
        G.Link(G.Get(C.Hidden,Col,Row+1),S->FindPinChecked(TEXT("bPickA")));
        auto* Print=G.Call(UTextBlock::StaticClass(),TEXT("SetText"),Col+2,Row,Text);
        G.Link(S->GetReturnValuePin(),Print->FindPinChecked(TEXT("InText")));return G.Run(Start,Print);
    }
    UK2Node_CallFunction* Read = ReadCloakVisibility(C,G, Mesh, Col, Row);
    UK2Node_CallFunction* Choose = G.Call(UKismetMathLibrary::StaticClass(), TEXT("SelectText"), Col + 1, Row + 1);
    G.DefaultText(Choose, TEXT("A"), TEXT("ON"));
    G.DefaultText(Choose, TEXT("B"), TEXT("OFF"));
    G.Link(Read->GetReturnValuePin(), Choose->FindPinChecked(TEXT("bPickA")));
    UK2Node_CallFunction* Update = G.Call(UTextBlock::StaticClass(), TEXT("SetText"), Col + 2, Row, Text);
    G.Link(Choose->GetReturnValuePin(), Update->FindPinChecked(TEXT("InText")));
    return G.Run(G.Run(Start, Read), Update);
}

#include "PanelBounds.inl"
#include "PanelPalette.inl"
// Both the panel input gate and the per-slot visibility graph are generated
// from the same parent selections. A disabled outfit never changes child state.
UEdGraphPin* HiddenBy(FPanelGraph& G,const TArray<TPair<FName,int32>>& Rules,int X,int Y){
    UEdGraphPin* Hidden=nullptr;
    for(const auto& Test:Rules){
        auto* Block=G.Get(Test.Key,X,Y);
        if(Test.Value!=INDEX_NONE)Block=G.Math(TEXT("NotEqual_IntInt"),Block,X+1,Y,nullptr,*FString::FromInt(Test.Value));
        Hidden=Hidden?G.Math(TEXT("BooleanOR"),Hidden,X+2,Y,Block):Block;
        --Y;
    }
    return Hidden;
}
void RefreshOutfits(FPanelGraph& G,UEdGraphPin* In){
    auto* Flow=G.Branch(In,G.Get(TEXT("SPRefresh"),9,70),10,70)->GetThenPin();
    int Y=70;
    for(const auto& C:SPSettings().Controls){
        if(!C.Parents.IsEmpty()){
            auto* Enabled=G.Call(UWidget::StaticClass(),TEXT("SetIsEnabled"),14,Y,G.Get(C.Button,13,Y+1));
            auto* Locked=HiddenBy(G,C.Parents,10,Y-1);
            G.Link(G.Math(TEXT("Not_PreBool"),Locked,13,Y-1),Enabled->FindPinChecked(TEXT("bInIsEnabled")));
            Flow=G.Run(Flow,Enabled);Y+=3;
        }
        if(!C.Outfit())continue;
        auto* Choice=G.Get(C.Hidden,14,Y+1);
        for(bool Title:{false,true}){
            UEdGraphPin* Value=nullptr;
            auto Label=[&](int I){return Title?C.Title+TEXT(" · ")+C.ChoiceNames[I]:C.Badge(I);};
            for(int I=1;I<C.Count();++I){
                auto* Is=G.Math(TEXT("EqualEqual_IntInt"),Choice,15,Y+I,nullptr,*FString::FromInt(I));
                auto* Select=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectText"),16,Y+I);
                G.Link(Is,Select->FindPinChecked(TEXT("bPickA")));
                G.DefaultText(Select,TEXT("A"),*Label(I));
                if(Value)G.Link(Value,Select->FindPinChecked(TEXT("B")));else G.DefaultText(Select,TEXT("B"),*Label(0));
                Value=Select->GetReturnValuePin();
            }
            auto* Set=G.Call(UTextBlock::StaticClass(),TEXT("SetText"),18,Y,G.Get(Title?C.Caption:C.Status,17,Y+1));
            G.Link(Value,Set->FindPinChecked(TEXT("InText")));Flow=G.Run(Flow,Set);Y+=C.Count()+2;
        }
    }
    for(int32 MorphIndex=0;MorphIndex<SPSettings().MorphControls.Num();++MorphIndex){
        const auto& M=SPSettings().MorphControls[MorphIndex];
        if(M.Mode==TEXT("FOLLOW"))continue;
        auto* Slider=G.Get(M.SliderWidget,16,Y+1);
        UEdGraphPin* Value=G.Get(M.Mode==TEXT("ANIMATED")?M.SpeedState:M.ValueState,17,Y+1);
        auto* Number=G.Call(UKismetTextLibrary::StaticClass(),TEXT("Conv_DoubleToText"),18,Y+1);
        G.Link(Value,Number->FindPinChecked(TEXT("Value")));
        G.Default(Number,TEXT("MaximumFractionalDigits"),TEXT("2"));
        auto* StatusText=G.Call(UTextBlock::StaticClass(),TEXT("SetText"),20,Y,G.Get(M.Status,17,Y+1));
        G.Link(Number->GetReturnValuePin(),StatusText->FindPinChecked(TEXT("InText")));
        Flow=G.Run(Flow,StatusText);
        if(M.Mode==TEXT("ANIMATED")){
            Value=G.Math(TEXT("Divide_DoubleDouble"),G.Math(TEXT("Subtract_DoubleDouble"),Value,18,Y+1,nullptr,TEXT("0.1")),19,Y+1,nullptr,TEXT("1.9"));
        }
        auto* Set=G.Call(USlider::StaticClass(),TEXT("SetValue"),20,Y,Slider);
        G.Link(Value,Set->FindPinChecked(TEXT("InValue")));Flow=G.Run(Flow,Set);Y+=2;
        if(M.Mode==TEXT("ANIMATED")){
            auto* Play=G.Get(M.PlayButton,16,Y+1);
            auto* Checked=G.Call(UCheckBox::StaticClass(),TEXT("SetIsChecked"),20,Y,Play);
            G.Link(G.Get(M.PlayingState,17,Y+1),Checked->FindPinChecked(TEXT("InIsChecked")));
            Flow=G.Run(Flow,Checked);Y+=2;
            auto* Caption=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectText"),18,Y);
            G.Link(G.Get(M.PlayingState,17,Y+1),Caption->FindPinChecked(TEXT("bPickA")));
            G.DefaultText(Caption,TEXT("A"),TEXT("PAUSE"));G.DefaultText(Caption,TEXT("B"),TEXT("PLAY"));
            const FName CaptionName(*FString::Printf(TEXT("SPMorphPlayLabel_%d"),MorphIndex));
            auto* DrawText=G.Call(UTextBlock::StaticClass(),TEXT("SetText"),20,Y,G.Get(CaptionName,17,Y+1));
            G.Link(Caption->GetReturnValuePin(),DrawText->FindPinChecked(TEXT("InText")));
            Flow=G.Run(Flow,DrawText);
        }
    }
}
#include "PreviewSync.inl"
#include "FollowEntry.inl"
#include "PanelDisk.inl"

// Project desktop coordinates into the actual, possibly translated and DPI-scaled
// UMG track. No viewport state or input mode is changed by the controls.
void InstallMorphTracks(UWidgetBlueprint* BP){
    for(const auto& M:SPSettings().MorphControls){
        if(M.Mode==TEXT("FOLLOW"))continue;
        auto* Entry=SPFunction(BP,M.Sample());
        FPanelGraph G(Entry->GetGraph());
        auto* Root=G.Get(Panel,0,2);
        auto* Open=G.Call(UWidget::StaticClass(),TEXT("IsVisible"),1,2,Root);
        auto* Free=G.Math(TEXT("Not_PreBool"),G.Get(TEXT("bIsMovingPanel"),0,4),1,4);
        auto* Guard=G.Branch(Entry->FindPinChecked(UEdGraphSchema_K2::PN_Then),
            G.Math(TEXT("BooleanAND"),Free,2,3,Open->GetReturnValuePin()),3,0);
        auto* Track=G.Get(M.Track(),3,2);
        auto* Geometry=G.Call(UWidget::StaticClass(),TEXT("GetTickSpaceGeometry"),4,2,Track);
        auto* Size=G.Call(USlateBlueprintLibrary::StaticClass(),TEXT("GetLocalSize"),5,2);
        G.Link(Geometry->GetReturnValuePin(),Size->FindPinChecked(TEXT("Geometry")));
        auto SplitX=[&](UEdGraphPin* Vector,int X,int Y){
            auto* Split=G.Call(UKismetMathLibrary::StaticClass(),TEXT("BreakVector2D"),X,Y);
            G.Link(Vector,Split->FindPinChecked(TEXT("InVec")));
            return Split->FindPinChecked(TEXT("X"));
        };
        auto* Width=SplitX(Size->GetReturnValuePin(),6,2);
        auto* Ready=G.Branch(Guard->GetThenPin(),G.Math(TEXT("Greater_DoubleDouble"),Width,7,2,nullptr,TEXT("12")),8,0);
        auto* Cursor=G.Call(UWidgetLayoutLibrary::StaticClass(),TEXT("GetMousePositionOnPlatform"),9,0);
        auto* Read=G.Run(Ready->GetThenPin(),Cursor);
        auto* Local=G.Call(USlateBlueprintLibrary::StaticClass(),TEXT("AbsoluteToLocal"),10,2);
        G.Link(Geometry->GetReturnValuePin(),Local->FindPinChecked(TEXT("Geometry")));
        G.Link(Cursor->GetReturnValuePin(),Local->FindPinChecked(TEXT("AbsoluteCoordinate")));
        auto* Pos=SplitX(Local->GetReturnValuePin(),11,2);
        auto* Travel=G.Math(TEXT("Subtract_DoubleDouble"),Width,12,4,nullptr,TEXT("10"));
        auto* Shifted=G.Math(TEXT("Subtract_DoubleDouble"),Pos,12,2,nullptr,TEXT("5"));
        auto* Ratio=G.Math(TEXT("Divide_DoubleDouble"),Shifted,13,2,Travel);
        auto* Limit=G.Call(UKismetMathLibrary::StaticClass(),TEXT("FClamp"),14,2);
        G.Link(Ratio,Limit->FindPinChecked(TEXT("Value")));
        G.Default(Limit,TEXT("Min"),TEXT("0"));G.Default(Limit,TEXT("Max"),TEXT("1"));
        auto* Value=Limit->GetReturnValuePin();
        const bool Speed=M.Mode==TEXT("ANIMATED");
        if(Speed)Value=G.Math(TEXT("Add_DoubleDouble"),
            G.Math(TEXT("Multiply_DoubleDouble"),Value,15,2,nullptr,TEXT("1.9")),16,2,nullptr,TEXT("0.1"));
        const FName State=Speed?M.SpeedState:M.ValueState;
        auto* Different=G.Math(TEXT("NotEqual_DoubleDouble"),G.Get(State,16,4),17,2,Value);
        auto* Write=G.Branch(Read,Different,18,0);
        auto* Flow=G.Set(Write->GetThenPin(),State,19,0,Value);
        Flow=G.Set(Flow,TEXT("SPRefresh"),20,0,nullptr,TEXT("true"));
        G.Set(Flow,TEXT("bSPChanged"),21,0,nullptr,TEXT("true"));
    }
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}

PPin MorphPredicate(FPanelGraph& G,const TArray<FSPMorphTest>& Tests,bool Invert,int X,int32& Row){
    PPin All=nullptr;
    for(const auto& Test:Tests){
        PPin Pass=nullptr;
        if(Test.Choice==INDEX_NONE){
            Pass=G.Math(TEXT("Not_PreBool"),G.Get(Test.State,X,Row),X+1,Row);
        }else{
            Pass=G.Math(TEXT("EqualEqual_IntInt"),G.Get(Test.State,X,Row),X+1,Row,nullptr,*FString::FromInt(Test.Choice));
        }
        All=All?G.Math(TEXT("BooleanAND"),All,X+2,Row,Pass):Pass;
        Row+=2;
    }
    if(!All){
        auto* Always=G.Call(UKismetMathLibrary::StaticClass(),TEXT("EqualEqual_IntInt"),X,Row);
        G.Default(Always,TEXT("A"),TEXT("0"));G.Default(Always,TEXT("B"),TEXT("0"));
        All=Always->GetReturnValuePin();
        Row+=2;
    }
    if(Invert)All=G.Math(TEXT("Not_PreBool"),All,X+3,Row);
    return All;
}

PPin AdvanceAnimatedMorphs(FPanelGraph& G,PPin In,PPin DeltaTime,int X,int Y){
    TArray<const FSPMorphControl*> Animated;
    for(const auto& Group:SPSettings().MorphControls)if(Group.Mode==TEXT("ANIMATED"))Animated.Add(&Group);
    if(Animated.IsEmpty())return In;
    auto* Seq=G.Sequence(In,X,Y);
    while(!Seq->GetThenPinGivenIndex(Animated.Num()))Seq->AddInputPin();
    int32 Row=Y+4;
    for(int32 Idx=0;Idx<Animated.Num();++Idx){
        const auto& Group=*Animated[Idx];
        PPin Any=nullptr;
        for(const int32 MemberIdx:Group.Members){
            const auto& M=SPSettings().Morphs[MemberIdx];
            PPin Allowed=MorphPredicate(G,M.ConditionTests,M.ConditionInvert,X+1,Row);
            Any=Any?G.Math(TEXT("BooleanOR"),Any,X+5,Row,Allowed):Allowed;
            Row+=2;
        }
        if(!Any)continue;
        auto* Enabled=G.Math(TEXT("BooleanAND"),G.Get(Group.PlayingState,X+5,Row),X+6,Row,Any);
        auto* Playing=G.Branch(Seq->GetThenPinGivenIndex(Idx),Enabled,X+7,Row);
        auto* ClampDt=G.Call(UKismetMathLibrary::StaticClass(),TEXT("FClamp"),X+7,Row+2);
        G.Link(DeltaTime,ClampDt->FindPinChecked(TEXT("Value")));
        G.Default(ClampDt,TEXT("Min"),TEXT("0"));G.Default(ClampDt,TEXT("Max"),TEXT("0.1"));
        auto* Advance=G.Math(TEXT("Multiply_DoubleDouble"),ClampDt->GetReturnValuePin(),X+8,Row+2,G.Get(Group.SpeedState,X+7,Row+3));
        auto* Directed=G.Math(TEXT("Multiply_DoubleDouble"),Advance,X+9,Row+2,G.Get(Group.DirectionState,X+8,Row+3));
        auto* Next=G.Math(TEXT("Add_DoubleDouble"),G.Get(Group.ValueState,X+9,Row+3),X+10,Row+2,Directed);
        auto* ClampVal=G.Call(UKismetMathLibrary::StaticClass(),TEXT("FClamp"),X+11,Row+2);
        G.Link(Next,ClampVal->FindPinChecked(TEXT("Value")));
        G.Default(ClampVal,TEXT("Min"),TEXT("0"));G.Default(ClampVal,TEXT("Max"),TEXT("1"));
        auto* Saved=G.Set(Playing->GetThenPin(),Group.ValueState,X+12,Row,ClampVal->GetReturnValuePin());
        auto* Top=G.Math(TEXT("GreaterEqual_DoubleDouble"),G.Get(Group.ValueState,X+12,Row+2),X+13,Row+2,nullptr,TEXT("1"));
        auto* Bottom=G.Math(TEXT("LessEqual_DoubleDouble"),G.Get(Group.ValueState,X+12,Row+3),X+13,Row+3,nullptr,TEXT("0"));
        auto* Positive=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectFloat"),X+14,Row+3);
        G.Default(Positive,TEXT("A"),TEXT("1"));
        G.Link(G.Get(Group.DirectionState,X+13,Row+4),Positive->FindPinChecked(TEXT("B")));
        G.Link(Bottom,Positive->FindPinChecked(TEXT("bPickA")));
        auto* DirNext=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectFloat"),X+15,Row+2);
        G.Default(DirNext,TEXT("A"),TEXT("-1"));
        G.Link(Positive->GetReturnValuePin(),DirNext->FindPinChecked(TEXT("B")));
        G.Link(Top,DirNext->FindPinChecked(TEXT("bPickA")));
        G.Set(Saved,Group.DirectionState,X+16,Row,DirNext->GetReturnValuePin());
        Row+=6;
    }
    return Seq->GetThenPinGivenIndex(Animated.Num());
}

void AddTick(FPanelGraph& G)
{
    UEdGraphPin* Tick = G.Event(TEXT("Tick"), 0);
    UEdGraphPin* DeltaTime = Tick->GetOwningNode()->FindPinChecked(TEXT("InDeltaTime"));
    auto* Geometry=G.Call(USlateBlueprintLibrary::StaticClass(),TEXT("GetLocalSize"),-21,2);
    G.Link(Tick->GetOwningNode()->FindPinChecked(TEXT("MyGeometry")),Geometry->FindPinChecked(TEXT("Geometry")));
    if(HasPeerWake())Tick=MotionTick(G,Tick);
    Tick=G.Set(Tick,TEXT("SPLocalSize"),-20,0,Geometry->GetReturnValuePin());
    // Give a team rebuild a short, bounded gap with no input owner. Do not
    // run a full world search every tick while no recently rendered peer exists.
    auto* Player=G.Call(UWidget::StaticClass(),TEXT("GetOwningPlayer"),-24,6)->GetReturnValuePin();
    auto* Delay=G.Get(TEXT("SPIdle"),-23,6);
    auto* Delayed=G.Branch(Tick,G.Math(TEXT("Greater_IntInt"),Delay,-22,6,nullptr,TEXT("0")),-21,6);
    auto* Local=G.Branch(Delayed->GetThenPin(),G.Valid(Player,-21,9),-20,8);
    auto* Input=Chord(G,Player,SPSettings().PanelKey,-21,12);
    int32 WakeY=15;
    for(const auto& C:SPSettings().Controls){
        Input=G.Math(TEXT("BooleanOR"),Input,-19,WakeY,Chord(G,Player,C.Key,-21,WakeY));WakeY+=3;
    }
    auto* Wake=G.Branch(Local->GetThenPin(),Input,-19,9);
    G.Set(Wake->GetElsePin(),TEXT("SPIdle"),-18,10,G.Math(TEXT("Subtract_IntInt"),Delay,-19,11,nullptr,TEXT("1")));
    auto* Go=G.Set(Delayed->GetElsePin(),TEXT("SPIdle"),-18,6,nullptr,TEXT("0"));
    G.Link(Wake->GetThenPin(),Go->GetOwningNode()->FindPinChecked(UEdGraphSchema_K2::PN_Execute));
    Tick=Go;
    // An invalid/hidden initiating component may have been replaced by a menu preview.
    auto* Early=G.Sequence(Tick,-17,0);
    auto* Old=G.Get(TargetMesh,-17,-2);
    auto* Exists=G.Branch(Early->GetThenPinGivenIndex(0),G.Valid(Old,-16,-2),-15,-1);
    auto* Usable=G.Branch(Exists->GetThenPin(),Eligible(G,Old,-13,-2),-10,-1);
    PPin Stale=nullptr;LiveBranch(G,Usable->GetThenPin(),Old,-11,-6,&Stale);
    auto* Recover=G.Sequence(Exists->GetElsePin(),-9,-1);G.Link(Usable->GetElsePin(),Recover->GetExecPin());G.Link(Stale,Recover->GetExecPin());Recover->AddInputPin();
    auto* Pending=G.Get(TEXT("SPStageActors"),-9,-3);
    auto* Running=G.Branch(Recover->GetThenPinGivenIndex(0),G.Array(TEXT("Array_IsNotEmpty"),Pending,-8,-3)->GetReturnValuePin(),-7,-2);
    G.Invoke(Running->GetElsePin(),TEXT("SPDiscover"),-6,-2);
    auto* Preferred=G.Get(TEXT("SPPreferred"),-7,-4);
    auto* Any=G.Math(TEXT("GreaterEqual_IntInt"),Preferred,-6,-4,nullptr,TEXT("0"));
    // Try one bounded pass on handoff as well as first open. Do not hold a visible
    // panel or mouse capture while looking for the replacement.
    auto* Probe=G.Branch(Recover->GetThenPinGivenIndex(1),Any,-4,-4);
    G.Invoke(Probe->GetElsePin(),TEXT("SPSeek"),-3,-4);
    auto* Hits=G.Get(TEXT("SPTargets"),-8,-3);
    auto* Rebind=G.Branch(Recover->GetThenPinGivenIndex(2),Any,-6,-2);
    auto* Bound=G.Set(Rebind->GetThenPin(),TargetMesh,-4,-2,G.At(Hits,Preferred,-5,-3));
    G.Set(ClearPartSearch(G,Bound,-3,-4),DirtyName,2,-2,nullptr,TEXT("true"));
    auto* Cleared=G.Set(Rebind->GetElsePin(),TargetMesh,-4,-1);
    ClearPartSearch(G,Cleared,-3,-1);
    auto* Waiting=G.Branch(Early->GetThenPinGivenIndex(1),G.Array(TEXT("Array_IsNotEmpty"),Pending,-3,6)->GetReturnValuePin(),-2,6);
    // Never queue F8 during a scan. A held key is consumed until released.
    auto* PC=G.Call(UWidget::StaticClass(),TEXT("GetOwningPlayer"),-3,8)->GetReturnValuePin();
    auto* Offscreen=G.Sequence(Waiting->GetThenPin(),-3,13);
    auto* HeldPanel=G.Get(Panel,-4,14);
    auto* Safe=G.Branch(Offscreen->GetThenPinGivenIndex(0),G.Valid(HeldPanel,-3,14),-2,13);
    auto* Suspend=G.Branch(Safe->GetThenPin(),G.Call(UWidget::StaticClass(),TEXT("IsVisible"),-1,14,HeldPanel)->GetReturnValuePin(),0,13);
    auto* HideNow=G.Sequence(Suspend->GetThenPin(),1,14);
    G.Set(ClosePanel(G,HideNow,2,14),TEXT("bSPPendingOpen"),9,14,nullptr,TEXT("false"));
    auto* Queued=G.Branch(Offscreen->GetThenPinGivenIndex(1),G.Valid(PC,-2,9),-1,8);
    auto* Discard=ClearRequests(G,Queued->GetThenPin(),1,10);
    Discard=G.Set(Discard,TEXT("bSPPendingOpen"),2,9,nullptr,TEXT("false"));
    G.Set(Discard,F8WasDown,3,9,KeyDown(G,PC,*SPSettings().PanelKey,4,12));
    Tick=Waiting->GetElsePin();
    UEdGraphPin* Mesh = G.Get(TargetMesh, 0, 1);
    UK2Node_IfThenElse* HasMesh = G.Branch(Tick, G.Valid(Mesh, 1, 1), 2, 0);
    UK2Node_CallFunction* IsMeshVisible = G.Call(USceneComponent::StaticClass(), TEXT("IsVisible"), 3, 3, Mesh);
    UK2Node_IfThenElse* HasVisibleMesh = G.Branch(HasMesh->GetThenPin(), IsMeshVisible->GetReturnValuePin(), 4, 0);

    UEdGraphPin* SlotMatches=Eligible(G,Mesh,2,1);
    UK2Node_CallFunction* GetLODs = G.Call(USkinnedMeshComponent::StaticClass(), TEXT("GetNumLODs"), 2, 2, Mesh);
    UEdGraphPin* HasLOD0 = G.Math(TEXT("Greater_IntInt"), GetLODs->GetReturnValuePin(), 3, 2, nullptr, TEXT("0"));
    UK2Node_IfThenElse* HasCloak = G.Branch(HasVisibleMesh->GetThenPin(),
        G.Math(TEXT("BooleanAND"), SlotMatches, 4, 1, HasLOD0), 5, 0);

    UEdGraphPin* Controller = G.Call(UWidget::StaticClass(), TEXT("GetOwningPlayer"), 5, 2)->GetReturnValuePin();
    UEdGraphPin* Border = G.Get(Panel, 5, 3);
    UEdGraphPin* Text = SPSettings().Controls.IsEmpty()
        ? G.Get(SPSettings().MorphControls[0].LabelWidget, 5, 4)
        : G.Get(SPSettings().Controls[0].Status, 5, 4);
    UEdGraphPin* HasWidgets = G.Math(TEXT("BooleanAND"), G.Valid(Border, 6, 3), 7, 3, G.Valid(Text, 6, 4));
    UEdGraphPin* Ready = G.Math(TEXT("BooleanAND"), G.Valid(Controller, 6, 2), 8, 2, HasWidgets);
    UK2Node_IfThenElse* HasOwnerAndWidgets = G.Branch(HasCloak->GetThenPin(), Ready, 9, 0);

    // A completed foreground search can find matching meshes but no input
    // owner. Restore and apply without opening, committing or latching any key.
    // Never mutate the search arrays while SPSeek is still consuming them.
    auto* CanSync=G.Branch(HasMesh->GetElsePin(),Ready,-3,22);
    auto* Stop=G.Sequence(CanSync->GetThenPin(),-2,22);
    auto* Silent=ClearRequests(G,ClosePanel(G,Stop,0,22),7,22);
    Silent=G.Set(Silent,TEXT("bSPPendingOpen"),8,22,nullptr,TEXT("false"));
    Silent=G.Set(Silent,F8WasDown,9,22,KeyDown(G,Controller,*SPSettings().PanelKey,10,24));
    for(int J=0;J<SPSettings().Routes.Num();++J){
        auto* Drain=G.Sequence(Silent,9+J,22);
        auto* Incoming=G.Get(SPPeer(J),9+J,24);
        auto* HasIncoming=G.Branch(Drain->GetThenPinGivenIndex(0),G.Valid(Incoming,9+J,25),10+J,24);
        Remember(G,HasIncoming->GetThenPin(),Incoming,11+J,25,false);
        Silent=G.Set(Drain->GetThenPinGivenIndex(1),SPPeer(J),10+J,22);
    }
    auto* Matches=G.Branch(Silent,G.Array(TEXT("Array_IsNotEmpty"),Hits,10,23)->GetReturnValuePin(),11,22);
    auto* Visual=G.Invoke(Matches->GetThenPin(),TEXT("SPRestore"),12,22);
    for(const auto& C:SPSettings().Controls)if(C.Palette())Visual=G.Invoke(Visual,C.Pick,13,22);
    Visual=AdvanceAnimatedMorphs(G,Visual,DeltaTime,13,30);
    Visual=G.Invoke(Visual,ApplyName,14,22);
    Visual=G.Run(Visual,G.Array(TEXT("Array_Clear"),Hits,15,22));
    Visual=G.Set(Visual,TEXT("SPMisses"),16,22,nullptr,TEXT("0"));
    auto* Retry=G.Branch(Inc(G,Matches->GetElsePin(),TEXT("SPMisses"),12,26),
        G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPMisses"),12,27),13,27,nullptr,TEXT("7")),14,26);
    auto* Pause=G.Set(Visual,TEXT("SPIdle"),17,22,nullptr,TEXT("24"));
    G.Link(Retry->GetThenPin(),Pause->GetOwningNode()->FindPinChecked(UEdGraphSchema_K2::PN_Execute));
    UK2Node_ExecutionSequence* Detach = G.Sequence(CanSync->GetElsePin(), 10, -4);
    G.Link(Local->GetElsePin(),Detach->GetExecPin());
    G.Link(Retry->GetElsePin(),Detach->GetExecPin());
    G.Link(HasVisibleMesh->GetElsePin(), Detach->GetExecPin());
    G.Link(HasCloak->GetElsePin(), Detach->GetExecPin());
    G.Link(HasOwnerAndWidgets->GetElsePin(), Detach->GetExecPin());
    UEdGraphPin* Detached = ClosePanel(G, Detach, 11, -4);
    Detached = ClearRequests(G, Detached, 16, -2);
    Detached = G.Set(Detached, TargetMesh, 18, -2);
    G.Run(Detached, G.Call(UWidget::StaticClass(), TEXT("RemoveFromParent"), 19, -2));

    auto* ResetMisses=G.Set(HasOwnerAndWidgets->GetThenPin(),TEXT("SPMisses"),9,2,nullptr,TEXT("0"));
    UK2Node_ExecutionSequence* HandleInput = G.Sequence(G.Invoke(ResetMisses,TEXT("SPRestore"),9,1), 10, 0);
    HandleInput->AddInputPin();HandleInput->AddInputPin();
    const auto& Settings=SPSettings();
    UEdGraphPin* F8Down=Chord(G,Controller,Settings.PanelKey,10,6);
    auto* Actions=G.Sequence(HandleInput->GetThenPinGivenIndex(0),10,17);
    int32 BranchIndex=0;
    for(const auto& C:Settings.Controls){
        int32 R=18+BranchIndex*5;
        Actions->AddInputPin();
        auto* Down=Chord(G,Controller,C.Key,10,R+1);
        auto* Trigger=G.Math(TEXT("BooleanOR"),KeyPressed(G,Down,C.Held,11,R+1),14,R+1,G.Get(C.Request,13,R+2));
        if(!C.Parents.IsEmpty()){
            auto* Disabled=HiddenBy(G,C.Parents,9,R+2);
            Trigger=G.Math(TEXT("BooleanAND"),Trigger,14,R+2,G.Math(TEXT("Not_PreBool"),Disabled,13,R+2));
        }
        auto* Want=G.Branch(Actions->GetThenPinGivenIndex(BranchIndex++),Trigger,15,R);
        if(C.Indexed()){
            auto* Plus=G.Math(TEXT("Add_IntInt"),G.Get(C.Hidden,14,R+3),15,R+3,nullptr,TEXT("1"));
            auto* Next=G.Math(TEXT("Percent_IntInt"),Plus,16,R+3,nullptr,*FString::FromInt(C.Count()));
            auto* Selected=G.Set(Want->GetThenPin(),C.Hidden,17,R,Next);
            if(C.Outfit())Selected=G.Set(Selected,TEXT("SPRefresh"),18,R+1,nullptr,TEXT("true"));
            G.Set(Selected,TEXT("bSPChanged"),18,R,nullptr,TEXT("true"));
            continue;
        }
        // Keep user intent separate from temporary visibility masks set by the game.
        auto* Flow=G.Set(Want->GetThenPin(),C.Hidden,16,R,G.Math(TEXT("Not_PreBool"),G.Get(C.Hidden,14,R+2),15,R+2));
        Flow=G.Set(Flow,TEXT("SPRefresh"),17,R,nullptr,TEXT("true"));
        Flow=G.Set(Flow,TEXT("bSPChanged"),18,R,nullptr,TEXT("true"));
        auto* Desired=G.Math(TEXT("Not_PreBool"),G.Get(C.Hidden,16,R+1),17,R+1);
        int32 X=18;
        if(Settings.Routes.Num()==1 && C.Parents.IsEmpty())for(int32 Index:C.Slots)for(int32 L=0;L<Settings.LODs;L++){
            auto* Show=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("ShowMaterialSection"),X++,R,Mesh);
            G.Default(Show,TEXT("MaterialID"),*FString::FromInt(Index));G.Default(Show,TEXT("SectionIndex"),*FString::FromInt(Index));
            G.Default(Show,TEXT("LODIndex"),*FString::FromInt(L));G.Link(Desired,Show->FindPinChecked(TEXT("bShow")));
            Flow=G.Run(Flow,Show);
        }
        RefreshStatus(C,G,Flow,Mesh,G.Get(C.Status,X,R+2),X,R);
    }
    for(const auto& M:Settings.MorphControls)if(M.Mode!=TEXT("FOLLOW")){
        Actions->AddInputPin();
        const int32 R=18+BranchIndex*5;
        auto* Held=G.Branch(Actions->GetThenPinGivenIndex(BranchIndex++),G.Get(M.Holding(),11,R+1),12,R);
        G.Invoke(Held->GetThenPin(),M.Sample(),13,R);
    }
    // Only sample viewport-local mouse coordinates while the title grip owns the press.
    auto* Moving=G.Branch(Actions->GetThenPinGivenIndex(BranchIndex),G.Get(TEXT("bIsMovingPanel"),10,-12),11,-12);
    G.Set(Moving->GetElsePin(),TEXT("bSPDragReady"),12,-11,nullptr,TEXT("false"));
    auto* Mouse=G.Call(UWidgetLayoutLibrary::StaticClass(),TEXT("GetMousePositionOnViewport"),12,-12);
    auto* Sample=G.Sequence(G.Run(Moving->GetThenPin(),Mouse),13,-12);
    auto* Warm=G.Branch(Sample->GetThenPinGivenIndex(0),G.Get(TEXT("bSPDragReady"),14,-13),15,-12);
    auto* Diff=G.Math(TEXT("Subtract_Vector2DVector2D"),Mouse->GetReturnValuePin(),16,-13,G.Get(TEXT("SPPrev"),15,-14));
    auto* NewPosition=G.Math(TEXT("Add_Vector2DVector2D"),G.Get(TEXT("SPOffset"),16,-14),17,-13,Diff);
    auto* Store=G.Set(Warm->GetThenPin(),TEXT("SPOffset"),18,-12,NewPosition);
    auto* Move=G.Call(UWidget::StaticClass(),TEXT("SetRenderTranslation"),19,-12,Border);
    G.Link(G.Get(TEXT("SPOffset"),18,-14),Move->FindPinChecked(TEXT("Translation")));G.Run(Store,Move);
    auto* SaveSample=G.Set(Sample->GetThenPinGivenIndex(1),TEXT("SPPrev"),15,-10,Mouse->GetReturnValuePin());
    G.Set(SaveSample,TEXT("bSPDragReady"),16,-10,nullptr,TEXT("true"));

    UK2Node_IfThenElse* WantsClose = G.Branch(HandleInput->GetThenPinGivenIndex(1),
        G.Get(CloseRequested, 11, 5), 12, 5);
    UEdGraphPin* F8Pressed = KeyPressed(G, F8Down, F8WasDown, 11, 6);
    UK2Node_IfThenElse* WantsPanelToggle = G.Branch(WantsClose->GetElsePin(), F8Pressed, 14, 5);
    UK2Node_CallFunction* CheckOpen = G.Call(UWidget::StaticClass(), TEXT("IsVisible"), 14, 6, Border);
    UK2Node_IfThenElse* WasOpen = G.Branch(WantsPanelToggle->GetThenPin(), CheckOpen->GetReturnValuePin(), 15, 5);
    UK2Node_ExecutionSequence* Hide = G.Sequence(WantsClose->GetThenPin(), 16, 8);
    G.Link(WasOpen->GetThenPin(), Hide->GetExecPin());
    ClosePanel(G, Hide, 17, 8);

    UEdGraphPin* Open = G.Set(WasOpen->GetElsePin(), CursorController, 16, 5, Controller);
    Open = G.Set(Open, SavedMouseVisible, 17, 5, G.GetMouse(Controller, 16, 6));
    Open = G.Set(Open, ShowMouseCursor, 18, 5, nullptr, TEXT("true"), Controller);
    // Preserve the last position. Fit it in local UMG coordinates after layout.
    auto* ResetPosition=G.Call(UWidget::StaticClass(),TEXT("SetRenderTranslation"),19,4,Border);
    G.Link(G.Get(TEXT("SPOffset"),19,3),ResetPosition->FindPinChecked(TEXT("Translation")));
    Open = SetPanelVisibility(G, G.Run(Open,ResetPosition), Border, TEXT("Visible"), 19, 5);
    Open=G.Set(Open,TEXT("SPRefresh"),20,5,nullptr,TEXT("true"));
    int32 XPos=21;
    for(const auto& C:Settings.Controls)if(!C.Indexed()){Open=RefreshStatus(C,G,Open,Mesh,G.Get(C.Status,XPos,7),XPos,5);XPos+=3;}
    if(!Settings.Background.IsEmpty())G.LoadBackground(Open,Settings.Background);
    auto* Bookkeeping=HandleInput->GetThenPinGivenIndex(2);
    XPos=11;
    for(const auto& C:Settings.Controls){Bookkeeping=G.Set(Bookkeeping,C.Held,XPos,12,KeyDown(G,Controller,*C.Key,XPos,13));++XPos;}
    Bookkeeping = G.Set(Bookkeeping, F8WasDown, 12, 12, KeyDown(G,Controller,*Settings.PanelKey,12,13));
    G.Set(ClearRequests(G, Bookkeeping, 13, 12),TEXT("bSPPendingOpen"),14,12,nullptr,TEXT("false"));
    auto* Final=G.Invoke(HandleInput->GetThenPinGivenIndex(3),TEXT("SPFitPanel"),12,50);
    for(const auto& C:Settings.Controls)if(C.Palette())Final=G.Invoke(Final,C.Pick,12,53);
    if(Settings.HasOutfits()||!Settings.MorphControls.IsEmpty()){
        auto* UI=G.Sequence(Final,12,55);
        RefreshOutfits(G,UI->GetThenPinGivenIndex(0));Final=UI->GetThenPinGivenIndex(1);
    }
    Final=AdvanceAnimatedMorphs(G,Final,DeltaTime,13,54);
    Final=G.Invoke(Final,TEXT("SPCommit"),13,50);UpdatePeers(G,Final,Border);
}
} // namespace

bool SPBuildDisk(UClass* PanelClass){return Disk::Build(PanelClass);}
void SPAddMotionLogic(UWidgetBlueprint* BP){SilentMotionWidget(BP);}
UEdGraphPin* SPFollowTarget(UEdGraph* Graph,UEdGraphPin* Component,UEdGraphPin*& Body){
    return ResolveFollowTarget(Graph,Component,Body);
}
void SPAddPanelLogic(UWidgetBlueprint* BP)
{
    check(BP && BP->SkeletonGeneratedClass);
    UEdGraph* Graph = FBlueprintEditorUtils::FindEventGraph(BP);
    check(Graph);

    AddVariable(BP, TargetMesh, USkeletalMeshComponent::StaticClass(), true);
    for(const auto& C:SPSettings().Controls) AddVariable(BP,C.Held);
    AddVariable(BP,TEXT("bSPDragReady"));
    for(const auto& M:SPSettings().MorphControls)if(M.Mode!=TEXT("FOLLOW"))AddVariable(BP,M.Holding());
    FEdGraphPinType DoubleType;DoubleType.PinCategory=UEdGraphSchema_K2::PC_Real;DoubleType.PinSubCategory=UEdGraphSchema_K2::PC_Double;
    for(const auto& M:SPSettings().MorphControls)if(M.Mode==TEXT("ANIMATED")){
        FBlueprintEditorUtils::AddMemberVariable(BP,M.DirectionState,DoubleType,TEXT("1"));
    }
    if(!SPSettings().Background.IsEmpty())AddVariable(BP,TEXT("bSPArtRequested"));
    FEdGraphPinType Vec;Vec.PinCategory=UEdGraphSchema_K2::PC_Struct;Vec.PinSubCategoryObject=TBaseStructure<FVector2D>::Get();
    FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPPrev"),Vec);
    FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPOffset"),Vec);
    FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPLocalSize"),Vec);
    AddVariable(BP, F8WasDown);
    AddVariable(BP, CursorController, APlayerController::StaticClass());
    AddVariable(BP, SavedMouseVisible);
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);

    FEdGraphPinType Flag;Flag.PinCategory=UEdGraphSchema_K2::PC_Boolean;
    for(FName Key:{Disk::Failed,Disk::Writing}){
        FBlueprintEditorUtils::AddMemberVariable(BP,Key,Flag);
        BP->NewVariables[FBlueprintEditorUtils::FindNewVariableIndex(BP,Key)].PropertyFlags|=CPF_Transient;
    }
    AddVariable(BP,DirtyName);
    Palette::Install(BP);InstallPeers(BP);InstallPanelBounds(BP);Disk::Attach(BP);InstallMorphTracks(BP);
    Graph->Modify();
    FPanelGraph G(Graph);
    AddTick(G);

    // Native removal also occurs on viewport teardown or when callers remove the widget directly.
    UK2Node_ExecutionSequence* Teardown = G.Sequence(G.Event(TEXT("Destruct"), -9), 1, -9);
    UEdGraphPin* Finish = ClosePanel(G, Teardown, 2, -9);
    Finish = ClearRequests(G, Finish, 7, -7);
    for(const auto& C:SPSettings().Controls) Finish=G.Set(Finish,C.Held,9,-7,nullptr,TEXT("false"));
    Finish = G.Set(Finish, F8WasDown, 10, -7, nullptr, TEXT("false"));
    for(const auto& C:SPSettings().Bindings)if(C.Palette()){
        Finish=G.Set(Finish,C.Cached,10,-8);
        if(C.SplitBase())Finish=G.Set(Finish,C.BackCached,10,-9);
    }
    for(const auto& C:SPSettings().Controls)if(C.Palette())Finish=G.Set(Finish,C.Loaded,10,-10,nullptr,TEXT("0"));
    if(!SPSettings().Background.IsEmpty()){
        auto* Img=G.Get(TEXT("SPPanelBackground"),11,-18);
        Finish=SetPanelVisibility(G,Finish,Img,TEXT("Collapsed"),12,-19);
        Finish=G.Run(Finish,G.Call(UImage::StaticClass(),TEXT("SetBrushFromTexture"),13,-19,Img));
        Finish=G.Set(Finish,TEXT("bSPArtRequested"),14,-19,nullptr,TEXT("false"));
    }
    Finish=G.Set(Finish, TargetMesh, 11, -7);
    for(int J=0;J<SPSettings().Routes.Num();++J)Finish=G.Set(Finish,SPPeer(J),9+J,-9);
    Finish=G.Run(Finish,G.Array(TEXT("Array_Clear"),G.Get(TEXT("SPTargets"),11,-6),12,-7));
    Finish=G.Run(Finish,G.Array(TEXT("Array_Clear"),G.Get(TEXT("SPStageActors"),12,-6),13,-7));
    Finish=G.Set(Finish,TEXT("SPIdle"),14,-7,nullptr,TEXT("0"));
    Finish=G.Set(Finish,TEXT("SPMisses"),15,-7,nullptr,TEXT("0"));
    if(HasPeerWake())Finish=ClearMotion(G,Finish);
    ClearPartSearch(G,Finish,16,-7);

    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}



